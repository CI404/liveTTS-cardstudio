# -*- coding: utf-8 -*-
"""卡 v3 校验规则：E8001–E8006 / W8001–W8002 / I8001（HANDOFF §11 / §12.2）。"""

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
from core import api, constants  # noqa: E402


class V3CardBase(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self._seq = 0

    def validate_card(self, **kwargs):
        self._seq += 1
        path = os.path.join(self.tmp, "v3-%02d.lcard" % self._seq)
        V.make_v3_card(path, **kwargs)
        return api.validate(path)

    def assert_exact(self, report, *expected):
        self.assertEqual(
            sorted(V.codes(report)),
            sorted(expected),
            "码集合不符：%s" % sorted(V.codes(report)),
        )


class V3BaselineTests(V3CardBase):
    def test_baseline_card_is_clean(self):
        report = self.validate_card()
        self.assertTrue(report["ok"], V.codes(report))
        self.assertTrue(report["importable"])
        self.assert_exact(report)
        normalized = report["normalized_manifest"]
        self.assertEqual(normalized["version"], 3)
        self.assertEqual(normalized["source_version"], 3)
        self.assertEqual(normalized["contents"]["anim"]["model"], "pmx/model.pmx")
        self.assertTrue(normalized["contents"]["live2dHint"]["present"])

    def test_v3_voice_is_optional(self):
        """v3 允许无语音（E3006 只对 v1/v2 生效）。"""
        report = self.validate_card()
        self.assertNotIn("E3006", V.codes(report))

    def test_v3_without_anim_is_not_warned_w3001(self):
        manifest = V.v3_baseline_manifest()
        manifest["contents"].pop("anim")
        report = self.validate_card(manifest_obj=manifest)
        self.assertTrue(report["ok"], V.codes(report))
        self.assertNotIn("W3001", V.codes(report), "v3 纯语音卡不该提示没有外观")

    def test_v3_empty_card_reports_e3001(self):
        manifest = {
            "format": "lcard",
            "version": 3,
            "id": "empty",
            "name": "空卡",
            "createdAt": V.CREATED_AT,
            "contents": {},
        }
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E3001")
        self.assertNotIn("I8001", V.codes(report), "空卡只报 E3001")

    def test_live2d_hint_suppresses_i8001(self):
        report = self.validate_card()
        self.assertNotIn("I8001", V.codes(report))

    def test_missing_live2d_hint_is_info_only(self):
        manifest = V.v3_baseline_manifest()
        manifest["contents"].pop("live2dHint")
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "I8001")
        self.assertTrue(report["ok"], "I8001 是 info，不影响 ok")
        self.assertTrue(report["importable"])

    def test_malformed_live2d_hint_treated_as_absent(self):
        manifest = V.v3_baseline_manifest(live2dHint=["not", "an", "object"])
        report = self.validate_card(manifest_obj=manifest)
        self.assertIn("I8001", V.codes(report))
        self.assertTrue(report["ok"])

    def test_v3_version_is_supported(self):
        report = self.validate_card()
        self.assertNotIn("E2004", V.codes(report))


class V3AnimRulesTests(V3CardBase):
    def _manifest_with_anim(self, anim):
        manifest = V.v3_baseline_manifest()
        manifest["contents"]["anim"] = anim
        return manifest

    def test_anim_type_live2d_is_e8001(self):
        manifest = self._manifest_with_anim({"type": "live2d", "model": "pmx/model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8001")
        self.assertFalse(report["ok"])
        self.assertTrue(report["parsable"], "E8001 不阻塞结构解析")
        message = V.issues_of(report, "E8001")[0]["message"]
        self.assertIn("live2d 模型请由用户单独导入", message)
        self.assertNotIn("E8002", V.codes(report), "live2d 归 E8001，不重复报 E8002")

    def test_anim_type_unknown_is_e8002(self):
        manifest = self._manifest_with_anim({"type": "vrm", "model": "pmx/model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8002")
        self.assertIn("vrm", V.issues_of(report, "E8002")[0]["message"])

    def test_anim_type_missing_is_e8002(self):
        manifest = self._manifest_with_anim({"model": "pmx/model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8002")
        self.assertIn("缺失", V.issues_of(report, "E8002")[0]["message"])

    def test_anim_not_object_is_e8002(self):
        manifest = self._manifest_with_anim("pmx/model.pmx")
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8002")

    def test_anim_model_missing_is_e8003(self):
        manifest = self._manifest_with_anim({"type": "pmx", "model": "pmx/nope.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8003")
        self.assertIn("pmx/nope.pmx", V.issues_of(report, "E8003")[0]["message"])
        self.assertFalse(report["importable"])

    def test_anim_model_empty_is_e8003(self):
        manifest = self._manifest_with_anim({"type": "pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8003")
        self.assertIn("未填写", V.issues_of(report, "E8003")[0]["message"])

    def test_anim_model_case_mismatch_is_e6006_not_e8003(self):
        manifest = self._manifest_with_anim({"type": "pmx", "model": "pmx/Model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E6006")
        self.assertNotIn("E8003", V.codes(report), "仅大小写不同归 E6006")

    def test_anim_model_traversal_is_e6003(self):
        manifest = self._manifest_with_anim({"type": "pmx", "model": "../model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E6003")

    def test_anim_model_backslash_is_e6001(self):
        manifest = self._manifest_with_anim({"type": "pmx", "model": "pmx\\model.pmx"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E6001")

    def test_anim_aux_path_missing_is_e8006(self):
        manifest = self._manifest_with_anim(
            {
                "type": "pmx",
                "model": "pmx/model.pmx",
                "rig": "rig.json",
                "expressions": "expressions.json",
                "materials": "materials.json",
                "idleBaked": "idle.json",
            }
        )
        report = self.validate_card(manifest_obj=manifest)
        self.assertEqual(sorted(V.codes(report)), ["E8006"] * 4)
        fields = sorted(item["message"].split("contents.anim.")[1].split(" ")[0] for item in V.issues_of(report, "E8006"))
        self.assertEqual(fields, ["expressions", "idleBaked", "materials", "rig"])

    def test_anim_aux_path_present_is_ok(self):
        manifest = self._manifest_with_anim(
            {
                "type": "pmx",
                "model": "pmx/model.pmx",
                "rig": "rig.json",
                "motion": "pmx/motion/wave.vmd",
            }
        )
        report = self.validate_card(
            manifest_obj=manifest,
            replace={"rig.json": b'{"version": 1}', "pmx/motion/wave.vmd": b"VMD"},
        )
        self.assert_exact(report)

    def test_anim_motion_missing_is_e8006(self):
        manifest = self._manifest_with_anim(
            {"type": "pmx", "model": "pmx/model.pmx", "motion": "pmx/motion/wave.vmd"}
        )
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8006")

    def test_anim_model_forbidden_live2d_not_double_reported(self):
        """contents.anim.type=live2d 时不检查 model / report 之外的其它码。"""
        manifest = self._manifest_with_anim({"type": "live2d", "model": "nope"})
        report = self.validate_card(manifest_obj=manifest)
        self.assert_exact(report, "E8001")


class V3ReportRulesTests(V3CardBase):
    def test_missing_report_on_v3_is_e8004(self):
        report = self.validate_card(remove=["report.json"])
        self.assert_exact(report, "E8004")
        self.assertFalse(report["importable"])
        self.assertTrue(report["parsable"], "缺 report 仍能解析 manifest")

    def test_missing_report_on_v2_is_not_e8004(self):
        path = os.path.join(self.tmp, "v2.lcard")
        H.make_card(path)
        report = api.validate(path)
        self.assertNotIn("E8004", V.codes(report))
        self.assertEqual(sorted(V.codes(report)), ["I5001", "I5002"])

    def test_report_invalid_json_is_e8005(self):
        report = self.validate_card(replace={"report.json": b"{oops"})
        self.assert_exact(report, "E8005")

    def test_report_non_object_is_e8005(self):
        report = self.validate_card(replace={"report.json": b"[]"})
        self.assert_exact(report, "E8005")
        self.assertIn("顶层不是 JSON 对象", V.issues_of(report, "E8005")[0]["message"])

    def test_report_empty_object_missing_all_keys(self):
        report = self.validate_card(report_obj={})
        self.assertEqual(len(V.issues_of(report, "E8005")), 7)
        self.assertEqual(set(V.codes(report)), {"E8005"})

    def test_report_missing_single_key(self):
        payload = V.default_report()
        payload.pop("textures")
        report = self.validate_card(report_obj=payload)
        self.assert_exact(report, "E8005")
        self.assertIn("缺少字段 textures", V.issues_of(report, "E8005")[0]["message"])

    def test_report_wrong_types(self):
        payload = {
            "version": "1",
            "source": [],
            "counts": 5,
            "textures": "x",
            "coverage": [],
            "warnings": {},
            "errors": {},
        }
        report = self.validate_card(report_obj=payload)
        self.assertEqual(len(V.issues_of(report, "E8005")), 7)

    def test_report_version_must_be_positive_int(self):
        for bad in (0, -1, "1", True):
            payload = V.default_report(version=bad)
            report = self.validate_card(report_obj=payload)
            self.assert_exact(report, "E8005")

    def test_w8001_over_budget(self):
        payload = V.default_report()
        payload["textures"]["bytesDecoded"] = constants.TEXTURE_BUDGET_BYTES + 1
        report = self.validate_card(report_obj=payload)
        self.assert_exact(report, "W8001")
        self.assertTrue(report["ok"], "W8001 是 warning")
        message = V.issues_of(report, "W8001")[0]["message"]
        self.assertIn("128 MB", message)
        self.assertIn("MB", message)

    def test_w8001_at_budget_is_quiet(self):
        payload = V.default_report()
        payload["textures"]["bytesDecoded"] = constants.TEXTURE_BUDGET_BYTES
        report = self.validate_card(report_obj=payload)
        self.assert_exact(report)

    def test_w8002_from_report_oversize(self):
        payload = V.default_report()
        payload["textures"]["oversize"] = [{"path": "pmx/tex/a.png", "w": 4096, "h": 4096}]
        report = self.validate_card(report_obj=payload)
        self.assert_exact(report, "W8002")
        self.assertIn("4096", V.issues_of(report, "W8002")[0]["message"])
        self.assertEqual(V.issues_of(report, "W8002")[0]["path"], "pmx/tex/a.png")

    def test_w8002_from_report_oversize_raw_ref_is_deduped(self):
        payload = V.default_report()
        payload["textures"]["oversize"] = [{"path": "tex\\a.png", "w": 4096, "h": 4096}]
        # 同时把实际图片也换成 4096（扫描分支不应重复报）
        report = self.validate_card(
            report_obj=payload, replace={"pmx/tex/a.png": V.png_header(4096, 4096)}
        )
        self.assertEqual(len(V.issues_of(report, "W8002")), 1)

    def test_w8002_scans_v3_image_headers(self):
        report = self.validate_card(
            replace={"pmx/tex/a.png": V.png_header(4096, 2048)},
        )
        self.assert_exact(report, "W8002")
        item = V.issues_of(report, "W8002")[0]
        self.assertEqual(item["path"], "pmx/tex/a.png")
        self.assertIn("4096", item["message"])
        self.assertIn("2048", item["message"].split("（")[1])

    def test_w8002_exact_2048_is_quiet(self):
        report = self.validate_card(replace={"pmx/tex/a.png": V.png_header(2048, 2048)})
        self.assert_exact(report)

    def test_w8002_does_not_scan_v2_cards(self):
        path = os.path.join(self.tmp, "v2big.lcard")
        H.make_card(path, replace={"live2d/textures/texture_00.png": V.png_header(4096, 4096)})
        report = api.validate(path)
        self.assertNotIn("W8002", V.codes(report), "v1/v2 既有规则不变：不扫贴图尺寸")

    def test_v2_with_report_is_also_structurally_checked(self):
        path = os.path.join(self.tmp, "v2report.lcard")
        H.make_card(path, replace={"report.json": b"{bad"})
        report = api.validate(path)
        self.assertIn("E8005", V.codes(report))
        self.assertNotIn("E8004", V.codes(report))


class V2WithAnimCompatTests(V3CardBase):
    def test_v2_card_with_anim_path_mismatch_reports_e8003(self):
        """对齐 §11.4 的 _cards/hk416pmxs.lcard：v2 + contents.anim，文件在卡根。"""
        manifest = {
            "format": "lcard",
            "version": 2,
            "id": "hk416pmxs",
            "name": "HK416 全尺寸(贴图缩)",
            "createdAt": V.CREATED_AT,
            "contents": {
                "anim": {"type": "pmx", "model": "pmx/HK416_V081.pmx"},
                "voice": {"dir": "vits"},
                "persona": "persona.txt",
                "lines": "vits/lines.json",
            },
        }
        files = {
            "HK416_V081.pmx": V.make_fake_pmx(["HK416_0001S.png"]),
            "HK416_0001S.png": V.png_header(64, 64),
            "persona.txt": b"persona",
            "lines.json": b'{"lines": []}',
            "vits/meta.json": b'{"model_text2dur":"a","model_mel2wav":"b","sample_rate":22050,"symbols":["_"]}',
            "vits/text2dur.ms": b"x",
            "vits/mel2wav.ms": b"x",
            "vits/lines.json": b'{"lines": []}',
        }
        path = os.path.join(self.tmp, "hk416pmxs-like.lcard")
        V.make_v3_card(path, manifest_obj=manifest, files=files, remove=["report.json"])
        report = api.validate(path)
        codes = V.codes(report)
        self.assertIn("E8003", codes)
        self.assertNotIn("E8004", codes, "v2 卡不要求 report.json")
        self.assertNotIn("E8002", codes)
        item = V.issues_of(report, "E8003")[0]
        self.assertIn("pmx/HK416_V081.pmx", item["message"])
        # v2 的 voice 仍然必需（既有规则不变）
        self.assertNotIn("E3006", codes)

    def test_v2_card_anim_valid_has_no_v3_report_requirement(self):
        manifest = {
            "format": "lcard",
            "version": 2,
            "id": "v2pmx",
            "name": "v2 pmx",
            "createdAt": V.CREATED_AT,
            "contents": {
                "anim": {"type": "pmx", "model": "pmx/model.pmx"},
                "voice": {"dir": "vits"},
                "persona": "persona.txt",
                "lines": "vits/lines.json",
            },
        }
        files = dict(H.base_files())
        files["pmx/model.pmx"] = V.make_fake_pmx([])
        path = os.path.join(self.tmp, "v2pmx.lcard")
        V.make_v3_card(path, manifest_obj=manifest, files=files, remove=["report.json"])
        report = api.validate(path)
        codes = V.codes(report)
        self.assertNotIn("E8003", codes)
        self.assertNotIn("E8004", codes)
        self.assertNotIn("I8001", codes)
        self.assertNotIn("W3001", codes, "anim 也是自带外观")
        self.assertTrue(report["ok"], codes)


if __name__ == "__main__":
    unittest.main()
