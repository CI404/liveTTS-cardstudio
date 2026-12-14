# -*- coding: utf-8 -*-
"""合成卡用例：把夹具覆盖不到的规则逐条打掉。

夹具（samples/）负责「真实形态回归」；本文件负责「边界形态」：
用 minimal-src 作底稿改一处，断言只多出目标码，落实 SPEC §6.0
「一个缺陷只给一个码」。
"""

import json
import os
import sys
import unittest
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import api, errors, rules  # noqa: E402


class SyntheticCardTest(unittest.TestCase):
    """每张合成卡放在独立临时目录，断言码集合。"""

    def setUp(self):
        self.tmp = H.temp_dir(self)
        self._seq = 0

    # -- 构造与校验 ---------------------------------------------------------

    def validate_card(self, manifest_obj=None, **kwargs):
        self._seq += 1
        path = os.path.join(self.tmp, "card%02d.lcard" % self._seq)
        H.make_card(path, manifest_obj=manifest_obj, **kwargs)
        return api.validate(path)

    def write_raw_card(self, entries, comment=b""):
        self._seq += 1
        path = os.path.join(self.tmp, "raw%02d.lcard" % self._seq)
        H.write_zip(path, entries, comment=comment)
        return api.validate(path)

    def assert_codes(self, report, *expected, allow=H.BASELINE_CODES):
        actual = set(H.codes(report))
        expected_set = set(expected) | set(allow)
        self.assertEqual(
            actual,
            expected_set,
            "码集合不符：实际 %s，期望 %s" % (sorted(actual), sorted(expected_set)),
        )

    def _manifest(self):
        return H.default_manifest()

    # -- 基线 ---------------------------------------------------------------

    def test_baseline_card_is_clean(self):
        report = self.validate_card()
        self.assertTrue(report["ok"], H.codes(report))
        self.assert_codes(report)


class ManifestStructureTests(SyntheticCardTest):
    def test_empty_card_only_reports_e3001(self):
        report = self.validate_card({"format": "lcard", "version": 2, "id": "u", "name": "n", "contents": {}})
        self.assert_codes(report, "E3001", allow=())
        self.assertNotIn("E3006", H.codes(report), "空卡不再报 E3006（SPEC §6.1）")
        self.assertTrue(report["parsable"])
        self.assertFalse(report["importable"])

    def test_missing_contents_reports_e2009_only(self):
        report = self.validate_card({"format": "lcard", "version": 2, "id": "u", "name": "n"})
        self.assert_codes(report, "E2009", allow=())

    def test_invalid_json_reports_e2001_not_e1002(self):
        manifest = self._manifest()
        files = H.base_files()
        entries = [("manifest.json", b'{"format": "lcard",')] + sorted(files.items())
        report = self.write_raw_card(entries)
        self.assertIn("E2001", H.codes(report))
        self.assertNotIn("E1002", H.codes(report), "manifest 存在但 JSON 非法 → 只报 E2001")
        self.assertFalse(report["parsable"])

    def test_missing_manifest_reports_e1002_not_e2001(self):
        files = H.base_files()
        report = self.write_raw_card(sorted(files.items()))
        self.assert_codes(report, "E1002", allow=())
        self.assertNotIn("E2001", H.codes(report))
        self.assertFalse(report["parsable"])
        self.assertIsNone(report["normalized_manifest"])

    def test_bom_reports_e1005(self):
        manifest = json.dumps(self._manifest(), ensure_ascii=False).encode("utf-8")
        files = H.base_files()
        entries = [("manifest.json", b"\xef\xbb\xbf" + manifest)] + sorted(files.items())
        report = self.write_raw_card(entries)
        self.assertIn("E1005", H.codes(report))
        self.assertFalse(report["parsable"], "带 BOM 的清单 App 解析不了")

    def test_zero_byte_manifest(self):
        files = H.base_files()
        entries = [("manifest.json", b"")] + sorted(files.items())
        report = self.write_raw_card(entries)
        self.assertIn("E1011", H.codes(report))
        self.assertIn("E2001", H.codes(report))
        self.assertNotIn("E1002", H.codes(report))

    def test_empty_archive(self):
        self._seq += 1
        path = os.path.join(self.tmp, "empty.lcard")
        with zipfile.ZipFile(path, "w"):
            pass
        report = api.validate(path)
        self.assertIn("E1011", H.codes(report))
        self.assertIn("E1002", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_format_wrong(self):
        manifest = self._manifest()
        manifest["format"] = "xcard"
        report = self.validate_card(manifest)
        self.assertIn("E2002", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_version_missing(self):
        manifest = self._manifest()
        manifest.pop("version")
        report = self.validate_card(manifest)
        self.assertIn("E2003", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_version_string_is_invalid(self):
        manifest = self._manifest()
        manifest["version"] = "2"
        self.assertIn("E2003", H.codes(self.validate_card(manifest)))

    def test_version_too_new(self):
        manifest = self._manifest()
        # 卡 v3 自 2.0 起已支持；版本过新用 4 验证 E2004
        manifest["version"] = 4
        report = self.validate_card(manifest)
        self.assertIn("E2004", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_version_one_is_normalized(self):
        manifest = self._manifest()
        manifest["version"] = 1
        report = self.validate_card(manifest)
        self.assertTrue(report["ok"], H.codes(report))
        self.assertIn("I2003", H.codes(report))
        self.assertEqual(report["normalized_manifest"]["source_version"], 1)
        self.assertEqual(report["normalized_manifest"]["version"], 2)

    def test_id_missing(self):
        manifest = self._manifest()
        manifest.pop("id")
        report = self.validate_card(manifest)
        self.assertIn("E2005", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_id_invalid(self):
        manifest = self._manifest()
        manifest["id"] = "Xya_2"
        report = self.validate_card(manifest)
        self.assert_codes(report, "E2006")
        self.assertTrue(report["parsable"], "id 非法但结构可解析")
        self.assertFalse(report["importable"])

    def test_id_reserved(self):
        manifest = self._manifest()
        manifest["id"] = "builtin"
        self.assert_codes(self.validate_card(manifest), "E2007")

    def test_name_missing(self):
        manifest = self._manifest()
        manifest["name"] = ""
        report = self.validate_card(manifest)
        self.assertIn("E2008", H.codes(report))
        self.assertFalse(report["parsable"])

    def test_unknown_top_level_field(self):
        manifest = self._manifest()
        manifest["unknownKey"] = 1
        self.assert_codes(self.validate_card(manifest), "W2005")

    def test_checks_and_min_app_version(self):
        manifest = self._manifest()
        manifest["checks"] = {"a": 1}
        manifest["minAppVersion"] = 2
        report = self.validate_card(manifest)
        self.assert_codes(report, "W2003", "W2004")

    def test_name_too_long(self):
        manifest = self._manifest()
        manifest["name"] = "长" * 41
        self.assert_codes(self.validate_card(manifest), "W2001")

    def test_created_at_bad_format(self):
        manifest = self._manifest()
        manifest["createdAt"] = "2026/12/11 00:00"
        self.assert_codes(self.validate_card(manifest), "W2002")

    def test_unknown_contents_block(self):
        manifest = self._manifest()
        manifest["contents"]["weird"] = {"x": 1}
        self.assert_codes(self.validate_card(manifest), "I2002")


class AvatarTests(SyntheticCardTest):
    def test_avatar_missing_is_warning(self):
        manifest = self._manifest()
        manifest["contents"].pop("avatar")
        report = self.validate_card(manifest)
        self.assert_codes(report, "W3001")
        self.assertTrue(report["importable"], "没有外观也能导入（沿用宿主外观）")

    def test_avatar_entry_missing(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"] = {"type": "live2d"}
        self.assert_codes(self.validate_card(manifest), "E3002")

    def test_avatar_entry_file_missing(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["entry"] = "live2d/nope.model3.json"
        self.assert_codes(self.validate_card(manifest), "E3003")

    def test_avatar_type_unknown(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["type"] = "hologram"
        self.assert_codes(self.validate_card(manifest), "E3004")

    def test_avatar_type_unsupported(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["type"] = "vrm"
        self.assert_codes(self.validate_card(manifest), "E3005")

    def test_avatar_entry_not_model3(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["entry"] = "persona.txt"
        self.assert_codes(self.validate_card(manifest), "E3015")

    def test_model3_invalid_json(self):
        report = self.validate_card(replace={"live2d/minimal.model3.json": b"{oops"})
        self.assert_codes(report, "E4001")

    def test_model3_without_file_references(self):
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps({"Version": 3}).encode()}
        )
        self.assert_codes(report, "E4002")

    def test_moc_missing(self):
        report = self.validate_card(remove=["live2d/minimal.moc3"])
        self.assert_codes(report, "E4003")

    def test_texture_missing(self):
        report = self.validate_card(remove=["live2d/textures/texture_00.png"])
        self.assert_codes(report, "E4004")

    def test_physics_missing(self):
        report = self.validate_card(remove=["live2d/minimal.physics3.json"])
        self.assert_codes(report, "E4005")

    def test_expression_missing(self):
        manifest = self._manifest()
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["FileReferences"]["Expressions"] = [{"Name": "happy", "File": "expressions/happy.exp3.json"}]
        report = self.validate_card(
            manifest,
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()},
        )
        self.assert_codes(report, "E4006")

    def test_motion_missing(self):
        report = self.validate_card(remove=["live2d/motions/idle.motion3.json"])
        self.assert_codes(report, "E4007")

    def test_sound_missing(self):
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["FileReferences"]["Motions"]["Idle"][0]["Sound"] = "motions/idle.wav"
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()}
        )
        self.assert_codes(report, "E4008")

    def test_zero_byte_moc(self):
        report = self.validate_card(replace={"live2d/minimal.moc3": b""})
        self.assert_codes(report, "E4009")

    def test_zero_byte_texture(self):
        report = self.validate_card(replace={"live2d/textures/texture_00.png": b""})
        self.assert_codes(report, "E4009")

    def test_absolute_reference(self):
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["FileReferences"]["Moc"] = "/abs/minimal.moc3"
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()}
        )
        self.assertIn("E4010", H.codes(report))

    def test_traversal_reference(self):
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["FileReferences"]["Textures"] = ["../textures/texture_00.png"]
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()}
        )
        self.assertIn("E4011", H.codes(report))

    def test_unreferenced_file_info(self):
        report = self.validate_card(
            replace={"live2d/minimal.xklive.json": b"{}", "live2d/cc_minimal.cfg": b""}
        )
        self.assertEqual(
            sorted(code for code in H.codes(report) if code == "I4001"),
            ["I4001", "I4001"],
        )

    def test_too_many_textures(self):
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["FileReferences"]["Textures"] = [
            "textures/texture_00.png" for _ in range(9)
        ]
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()}
        )
        self.assert_codes(report, "I4002")

    def test_model3_version_warning(self):
        model3 = json.loads(H.base_files()["live2d/minimal.model3.json"])
        model3["Version"] = 2
        report = self.validate_card(
            replace={"live2d/minimal.model3.json": json.dumps(model3).encode()}
        )
        self.assert_codes(report, "W4001")

    def test_moc_magic_warning(self):
        report = self.validate_card(replace={"live2d/minimal.moc3": b"XXXX" + b"\x00" * 1020})
        self.assert_codes(report, "W4002")


class VoiceTests(SyntheticCardTest):
    def test_voice_dir_missing(self):
        manifest = self._manifest()
        manifest["contents"]["voice"]["dir"] = "vits2"
        report = self.validate_card(manifest)
        self.assertIn("E3008", H.codes(report))
        self.assertNotIn("E3009", H.codes(report), "目录不存在时不再逐文件报 E3009")

    def test_voice_dir_is_file(self):
        manifest = self._manifest()
        manifest["contents"]["voice"]["dir"] = "persona.txt"
        self.assertIn("E3008", H.codes(self.validate_card(manifest)))

    def test_voice_dir_empty(self):
        manifest = self._manifest()
        manifest["contents"]["voice"] = {}
        self.assertIn("E3007", H.codes(self.validate_card(manifest)))

    def test_no_voice_block(self):
        manifest = self._manifest()
        manifest["contents"].pop("voice")
        report = self.validate_card(manifest)
        self.assertIn("E3006", H.codes(report))
        self.assertNotIn("E3001", H.codes(report), "有外观/人格时不是空卡")

    def test_meta_file_missing(self):
        report = self.validate_card(remove=["vits/meta.json"])
        self.assertIn("E3009", H.codes(report))
        message = [item["message"] for item in report["issues"] if item["code"] == "E3009"][0]
        self.assertIn("语音模型元信息", message)

    def test_ms_file_missing(self):
        report = self.validate_card(remove=["vits/text2dur.ms"])
        self.assertIn("E3009", H.codes(report))
        message = [item["message"] for item in report["issues"] if item["code"] == "E3009"][0]
        self.assertIn("缺少语音模型：vits/text2dur.ms", message)

    def test_ms_zero_bytes(self):
        report = self.validate_card(replace={"vits/text2dur.ms": b""})
        self.assert_codes(report, "E5001")

    def test_meta_invalid_json(self):
        report = self.validate_card(replace={"vits/meta.json": b"{bad"})
        self.assert_codes(report, "E3010", allow={"I5001"})

    def test_meta_missing_symbols(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta.pop("symbols")
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assert_codes(report, "E3011")
        self.assertNotIn("E5002", H.codes(report), "缺失归 E3011，值非法才是 E5002")

    def test_meta_missing_sample_rate(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta.pop("sample_rate")
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assertIn("E3011", H.codes(report))
        self.assertNotIn("E5003", H.codes(report))

    def test_symbols_empty(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["symbols"] = []
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assert_codes(report, "E5002")
        self.assertNotIn("E3011", H.codes(report), "存在但为空归 E5002")

    def test_sample_rate_invalid(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["sample_rate"] = 0
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assertIn("E5003", H.codes(report))
        self.assertNotIn("I5002", H.codes(report), "读不到合法采样率就不发 I5002")

    def test_model_field_not_string(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["model_text2dur"] = ""
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assert_codes(report, "E5004")

    def test_sample_rate_mismatch_warning(self):
        manifest = self._manifest()
        manifest["contents"]["voice"]["sampleRate"] = 48000
        report = self.validate_card(manifest)
        self.assert_codes(report, "W3006")
        message = [item["message"] for item in report["issues"] if item["code"] == "W3006"][0]
        self.assertIn("48000", message)
        self.assertIn("22050", message)

    def test_g2p_missing_warning(self):
        report = self.validate_card(remove=["vits/tts/accent_dict.json"])
        self.assert_codes(report, "W3007")

    def test_symbols_first_not_blank(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["symbols"][0] = "x"
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assert_codes(report, "W3008")

    def test_speakers_empty(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["speakers"] = []
        report = self.validate_card(replace={"vits/meta.json": json.dumps(meta).encode()})
        self.assert_codes(report, "W3009")

    def test_sample_rate_not_in_whitelist(self):
        meta = json.loads(H.base_files()["vits/meta.json"])
        meta["sample_rate"] = 19200
        manifest = self._manifest()
        manifest["contents"]["voice"]["sampleRate"] = 19200
        report = self.validate_card(
            manifest, replace={"vits/meta.json": json.dumps(meta).encode()}
        )
        self.assert_codes(report, "W5001")


class PersonaLinesTests(SyntheticCardTest):
    def test_persona_missing(self):
        report = self.validate_card(remove=["persona.txt"])
        self.assert_codes(report, "E3012")

    def test_persona_not_in_root(self):
        manifest = self._manifest()
        manifest["contents"]["persona"] = "prompt/persona.txt"
        report = self.validate_card(
            manifest, replace={"prompt/persona.txt": b"prompt"}
        )
        self.assert_codes(report, "W3002")

    def test_persona_empty_file_info(self):
        report = self.validate_card(replace={"persona.txt": b""})
        self.assert_codes(report, "I3001")

    def test_persona_undeclared_info(self):
        manifest = self._manifest()
        manifest["contents"].pop("persona")
        report = self.validate_card(manifest)
        self.assert_codes(report, "I3001")

    def test_persona_wrong_type(self):
        manifest = self._manifest()
        manifest["contents"]["persona"] = 123
        report = self.validate_card(manifest)
        self.assert_codes(report, "E3014", "I3001")

    def test_lines_missing(self):
        report = self.validate_card(remove=["vits/lines.json", "lines.json"])
        self.assertIn("E3013", H.codes(report))
        self.assertIn("W3004", H.codes(report))

    def test_lines_undeclared_info(self):
        manifest = self._manifest()
        manifest["contents"].pop("lines")
        report = self.validate_card(manifest)
        self.assert_codes(report, "I3002")

    def test_lines_wrong_type(self):
        manifest = self._manifest()
        manifest["contents"]["lines"] = ["lines.json"]
        report = self.validate_card(manifest)
        self.assertIn("E3014", H.codes(report))
        self.assertIn("I3002", H.codes(report))

    def test_lines_invalid_json(self):
        report = self.validate_card(
            replace={"vits/lines.json": b"{bad", "lines.json": b"{bad"}
        )
        self.assert_codes(report, "E5005")

    def test_lines_without_array(self):
        payload = json.dumps({"model": "x"}).encode()
        report = self.validate_card(replace={"vits/lines.json": payload, "lines.json": payload})
        self.assert_codes(report, "E5005")

    def test_lines_item_missing_key(self):
        payload = json.dumps({"lines": [{"text": "あ"}]}, ensure_ascii=False).encode()
        report = self.validate_card(replace={"vits/lines.json": payload, "lines.json": payload})
        self.assert_codes(report, "E5006")

    def test_lines_ids_mismatch(self):
        payload = json.dumps(
            {"lines": [{"key": "hello", "text": "あ", "ids": [0, 1], "w_ceil": [1]}]},
            ensure_ascii=False,
        ).encode()
        report = self.validate_card(replace={"vits/lines.json": payload, "lines.json": payload})
        self.assert_codes(report, "W5002")

    def test_lines_ids_out_of_range(self):
        payload = json.dumps(
            {"lines": [{"key": "hello", "text": "あ", "ids": [0, 999]}]},
            ensure_ascii=False,
        ).encode()
        report = self.validate_card(replace={"vits/lines.json": payload, "lines.json": payload})
        self.assert_codes(report, "W5003")

    def test_root_lines_only(self):
        manifest = self._manifest()
        manifest["contents"]["lines"] = "lines.json"
        report = self.validate_card(manifest, remove=["vits/lines.json"])
        self.assert_codes(report, "W3003", "W3004")

    def test_two_lines_differ(self):
        payload = json.dumps({"lines": [{"key": "other", "text": "い"}]}, ensure_ascii=False).encode()
        report = self.validate_card(replace={"vits/lines.json": payload})
        self.assert_codes(report, "W3005")


class ManifestPathTests(SyntheticCardTest):
    def test_backslash_path(self):
        manifest = self._manifest()
        manifest["contents"]["persona"] = "prompt\\persona.txt"
        self.assert_codes(self.validate_card(manifest), "E6001")

    def test_absolute_path(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["entry"] = "/abs/minimal.model3.json"
        self.assertIn("E6002", H.codes(self.validate_card(manifest)))

    def test_trailing_slash_path(self):
        manifest = self._manifest()
        manifest["contents"]["lines"] = "vits/"
        report = self.validate_card(manifest)
        self.assertIn("E6004", H.codes(report))
        self.assertNotIn("E3013", H.codes(report), "目录式路径由 E6004 负责")

    def test_illegal_character_path(self):
        manifest = self._manifest()
        manifest["contents"]["persona"] = "a|b.txt"
        report = self.validate_card(manifest)
        self.assertIn("E6005", H.codes(report))
        self.assertNotIn("E3012", H.codes(report))

    def test_case_mismatch_path(self):
        manifest = self._manifest()
        manifest["contents"]["avatar"]["entry"] = "Live2D/minimal.model3.json"
        report = self.validate_card(manifest)
        self.assert_codes(report, "E6006")
        self.assertNotIn("E3003", H.codes(report), "仅大小写不同不算缺失")


class ContainerRuleTests(SyntheticCardTest):
    def test_duplicate_entry(self):
        report = self.validate_card(extra=[("persona.txt", b"dup")])
        self.assert_codes(report, "E1006")

    def test_directory_entry(self):
        report = self.validate_card(extra=[("live2d/", b"")])
        self.assert_codes(report, "W1004")

    def test_store_method_info(self):
        report = self.validate_card(method=zipfile.ZIP_STORED)
        self.assert_codes(report, "I1001")

    def test_archive_comment_info(self):
        report = self.validate_card(comment=b"hello")
        self.assert_codes(report, "I1003")

    def test_manifest_not_first(self):
        report = self.validate_card(manifest_first=False)
        self.assert_codes(report, "I1002")

    def test_non_ascii_entry_is_warning(self):
        report = self.validate_card(extra=[("中文.txt", b"x")])
        self.assert_codes(report, "W1003")
        self.assertTrue(report["ok"], "W1003 是警告，不影响 ok")

    def test_absolute_entry(self):
        report = self.validate_card(extra=[("/abs.txt", b"x")])
        self.assert_codes(report, "E1007")

    def test_junk_file_warning(self):
        report = self.validate_card(extra=[(".DS_Store", b"junk")])
        self.assert_codes(report, "W1005")


class RuleStubTests(unittest.TestCase):
    """无法用真实 zip 便宜构造的维度（加密 / 大体积 / 未知压缩方式）直接打规则。"""

    def _ctx(self, entries):
        return rules.RuleContext(
            mode="lcard",
            container=H.make_stub_container(entries),
            source=None,
        )

    def test_encrypted_entry(self):
        ctx = self._ctx([H.make_stub_entry("manifest.json", flag_bits=0x0001)])
        result = rules.check_E1009(ctx)
        self.assertEqual(result[0]["code"], "E1009")

    def test_unsupported_compression(self):
        ctx = self._ctx([H.make_stub_entry("vits/meta.json", method=12)])
        result = rules.check_E1010(ctx)
        self.assertEqual(result[0]["code"], "E1010")
        self.assertIn("12", result[0]["message"])

    def test_oversized_archive_warning(self):
        ctx = self._ctx([H.make_stub_entry("big.ms", file_size=600 * 1024 * 1024)])
        result = rules.check_W1001(ctx)
        self.assertEqual(result["code"], "W1001")

    def test_too_many_files_warning(self):
        entries = [H.make_stub_entry("f%04d.txt" % i, file_size=1) for i in range(2001)]
        ctx = self._ctx(entries)
        result = rules.check_W1002(ctx)
        self.assertEqual(result["code"], "W1002")

    def test_empty_container(self):
        ctx = self._ctx([])
        result = rules.check_E1011(ctx)
        self.assertEqual(result["code"], "E1011")

    def test_rules_skip_without_container(self):
        ctx = rules.RuleContext(mode="dir", source=None)
        for func in (rules.check_E1004, rules.check_E1006, rules.check_E1007, rules.check_W1001):
            self.assertIsNone(func(ctx))


class TargetDirTests(SyntheticCardTest):
    def test_i2001_when_target_has_same_id(self):
        target = os.path.join(self.tmp, "cards")
        os.makedirs(target)
        with open(os.path.join(target, "unit.lcard"), "wb") as handle:
            handle.write(b"x")
        self._seq += 1
        path = os.path.join(self.tmp, "target-card.lcard")
        H.make_card(path)
        report = api.validate(path, target_dir=target)
        self.assert_codes(report, "I2001")
        self.assertTrue(report["ok"], "I2001 只是提示，不影响 ok")

    def test_i2001_skipped_without_target_dir(self):
        report = self.validate_card()
        self.assertNotIn("I2001", H.codes(report))


class DirModeIdentityTests(SyntheticCardTest):
    """素材目录模式的 id/name 判定（目录名只是占位，用户还能改）。"""

    def _copy_source(self, name):
        import shutil

        dest = os.path.join(self.tmp, name)
        shutil.copytree(str(H.minimal_src()), dest)
        return dest

    def test_derived_invalid_id_not_reported_without_meta(self):
        source = self._copy_source("我的角色")
        report = api.validate(source, mode="dir")
        self.assertNotIn("E2006", H.codes(report), "目录名生成的 id 只是占位，不应硬报错")
        self.assertTrue(report["ok"], H.codes(report))

    def test_explicit_invalid_id_is_reported(self):
        source = self._copy_source("src")
        report = api.validate(source, mode="dir", meta={"id": "星野爱", "name": "角色"})
        self.assertIn("E2006", H.codes(report))
        self.assertFalse(report["ok"])

    def test_pack_without_meta_refuses_invalid_derived_id(self):
        source = self._copy_source("我的角色")
        out = os.path.join(self.tmp, "derived.lcard")
        result = api.pack(source, out)
        self.assertFalse(result["ok"])
        self.assertIn("E2006", H.codes(result["source_report"]))
        self.assertFalse(os.path.exists(out))

    def test_pack_with_valid_meta_succeeds_for_chinese_dir(self):
        source = self._copy_source("我的角色")
        out = os.path.join(self.tmp, "cn.lcard")
        result = api.pack(source, out, meta={"id": "myrole", "name": "我的角色"})
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(api.validate(out)["importable"])


class EntryPointFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_validate_missing_file(self):
        report = api.validate(os.path.join(self.tmp, "nope.lcard"))
        self.assertEqual(H.codes(report), ["E1001"])
        self.assertFalse(report["parsable"])

    def test_validate_directory_as_lcard(self):
        report = api.validate(str(H.minimal_src()), mode="lcard")
        self.assertEqual(H.codes(report), ["E1001"])

    def test_validate_missing_directory(self):
        report = api.validate(os.path.join(self.tmp, "nope-dir"), mode="dir")
        self.assertEqual(H.codes(report), ["E1001"])

    def test_validate_auto_on_missing_path_defaults_to_lcard(self):
        report = api.validate(os.path.join(self.tmp, "nope.lcard"))
        self.assertEqual(H.codes(report), ["E1001"])

    def test_validate_bad_mode(self):
        with self.assertRaises(ValueError):
            api.validate(str(H.minimal_src()), mode="zip")

    def test_inspect_missing_file(self):
        result = api.inspect(os.path.join(self.tmp, "nope.lcard"))
        self.assertEqual(result["entries"], 0)
        self.assertEqual(result["uncompressed_bytes"], 0)
        self.assertIsNone(result["manifest"])
        self.assertEqual(result["top_level"], [])

    def test_rule_code_table_matches_error_table(self):
        spec_codes = set(errors.SPEC_CODES)
        rule_codes = set(rules.ALL_RULE_CODES)
        self.assertEqual(spec_codes, rule_codes)
        for code in errors.PACK_CODES:
            self.assertNotIn(code, rule_codes, "E7xxx 不进入 validate() 的规则集")


if __name__ == "__main__":
    unittest.main()
