# -*- coding: utf-8 -*-
"""report.json 构造 / pmxkit 可选依赖桥（HANDOFF §7、ALIGN §3）。"""

import json
import os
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
from core import constants, report  # noqa: E402


class BuildReportTests(unittest.TestCase):
    def test_minimal_report_has_required_keys(self):
        payload = report.minimal_report(source_pmx="x.pmx", size_bytes=123)
        for key in constants.REPORT_REQUIRED_KEYS:
            self.assertIn(key, payload)
        self.assertEqual(payload["version"], constants.REPORT_VERSION)
        self.assertEqual(payload["source"], {"pmx": "x.pmx", "sizeBytes": 123})
        self.assertEqual(set(payload["counts"]), set(constants.REPORT_COUNT_KEYS))
        self.assertTrue(all(value == 0 for value in payload["counts"].values()))
        self.assertEqual(set(payload["textures"]), set(constants.REPORT_TEXTURE_KEYS))
        self.assertEqual(payload["textures"]["missing"], [])
        self.assertEqual(payload["textures"]["oversize"], [])
        self.assertEqual(set(payload["coverage"]), set(constants.REPORT_COVERAGE_KEYS))
        self.assertEqual(payload["coverage"]["keyBones"], "0/6")
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        self.assertIs(payload["sdef"], False, "无 pmxkit 时 sdef 缺省 false")

    def test_build_report_from_analysis(self):
        analysis = {
            "counts": {"vertices": 10, "triangles": 20, "materials": 3, "bones": 4,
                       "morphs": 5, "rigidBodies": 6, "joints": 7},
            "textures": {
                "used": 2, "loaded": 2, "missing": ["m.png"], "converted": 0,
                "bytesBefore": 100, "bytesAfter": 100, "bytesDecoded": 4096,
                "oversize": [{"path": "a.png", "w": 4096, "h": 2048}],
            },
            "warnings": ["w1", "w2"],
            "errors": ["e1"],
        }
        payload = report.build_report(analysis, "src/model.pmx", 999)
        self.assertEqual(payload["source"], {"pmx": "src/model.pmx", "sizeBytes": 999})
        self.assertEqual(payload["counts"]["vertices"], 10)
        self.assertEqual(payload["textures"]["bytesDecoded"], 4096)
        self.assertEqual(payload["textures"]["oversize"], [{"path": "a.png", "w": 4096, "h": 2048}])
        self.assertEqual(payload["warnings"], ["w1", "w2"])
        self.assertEqual(payload["errors"], ["e1"])
        self.assertIs(payload["sdef"], False, "analysis 没给 sdef 时按 false")

    def test_build_report_carries_sdef_flag(self):
        payload = report.build_report({"sdef": True}, "sdef.pmx", 1)
        self.assertIs(payload["sdef"], True)
        self.assertIs(report.build_report({"sdef": False}, "x.pmx", 1)["sdef"], False)

    def test_build_report_fills_missing_subfields(self):
        payload = report.build_report({"counts": {"vertices": "bad"}}, "x.pmx", 5)
        self.assertEqual(payload["counts"]["vertices"], 0)
        self.assertEqual(payload["textures"]["used"], 0)
        self.assertEqual(set(payload["textures"]), set(constants.REPORT_TEXTURE_KEYS))
        self.assertEqual(set(payload["counts"]), set(constants.REPORT_COUNT_KEYS))

    def test_extra_warnings_and_errors_are_merged_and_deduped(self):
        payload = report.build_report(
            {"warnings": ["same", "w"], "errors": ["e"]},
            "x.pmx",
            1,
            warnings=["same", "w2"],
            errors=["e", "e2"],
        )
        self.assertEqual(payload["warnings"], ["same", "w", "w2"])
        self.assertEqual(payload["errors"], ["e", "e2"])

    def test_coverage_from_rig_and_expressions(self):
        analysis = {
            "rig": {
                "bones": {"center": 0, "upperBody": 1, "neck": 2, "head": 3,
                          "arm.L": 4, "arm.R": -1},
                "confidence": {"center": "high", "upperBody": "medium",
                               "neck": "low", "head": "high", "arm.L": "high"},
            },
            "expressions": {"groups": {"blink": [1, 2], "mouth": [], "blush": [5]}},
        }
        coverage = report.coverage_from_analysis(analysis)
        self.assertEqual(coverage["keyBones"], "4/6", "low 置信与 -1 不计入关键骨")
        self.assertTrue(coverage["blink"])
        self.assertFalse(coverage["mouth"])
        self.assertTrue(coverage["blush"])

    def test_coverage_prefers_analysis_values(self):
        analysis = {
            "coverage": {"keyBones": "6/6", "blink": False, "mouth": True, "blush": False},
            "rig": {"bones": {}, "confidence": {}},
            "expressions": {"groups": {"blink": [1]}},
        }
        coverage = report.coverage_from_analysis(analysis)
        self.assertEqual(coverage, {"keyBones": "6/6", "blink": False, "mouth": True, "blush": False})

    def test_bake_payloads_maps_idle_to_idle_json(self):
        analysis = {
            "rig": {"version": 1},
            "expressions": {"version": 1},
            "materials": {"version": 1},
            "idle": {"version": 1, "fps": 30},
        }
        payloads = report.bake_payloads(analysis)
        self.assertEqual(
            set(payloads),
            {constants.RIG_FILE, constants.EXPRESSIONS_FILE, constants.MATERIALS_FILE, constants.IDLE_FILE},
        )
        self.assertEqual(json.loads(payloads[constants.IDLE_FILE].decode("utf-8"))["fps"], 30)

    def test_bake_payloads_skip_missing_or_empty(self):
        payloads = report.bake_payloads({"rig": {}, "expressions": {"version": 1}, "idle": None})
        self.assertEqual(set(payloads), {constants.EXPRESSIONS_FILE})
        self.assertEqual(report.bake_payloads(None), {})

    def test_dump_json_is_utf8_without_bom(self):
        data = report.dump_json({"name": "中文"})
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("中文".encode("utf-8"), data)


class AnalyzePmxBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self.pmx = os.path.join(self.tmp, "model.pmx")
        with open(self.pmx, "wb") as handle:
            handle.write(V.make_fake_pmx([]))

    def test_analyze_without_pmxkit(self):
        with mock.patch.object(report, "_load_pmxkit", return_value=None):
            analysis, error = report.analyze_pmx(self.pmx)
        self.assertIsNone(analysis)
        self.assertIn("pmxkit 不可用", error)

    def test_analyze_with_fake_pmxkit(self):
        sentinel = {"counts": {"vertices": 1}}
        module = types.SimpleNamespace(analyze=lambda path: sentinel if path == self.pmx else None)
        with mock.patch.object(report, "_load_pmxkit", return_value=module):
            analysis, error = report.analyze_pmx(self.pmx)
        self.assertEqual(analysis, sentinel)
        self.assertEqual(error, "")

    def test_analyze_pmxkit_missing_function(self):
        with mock.patch.object(report, "_load_pmxkit", return_value=types.SimpleNamespace()):
            analysis, error = report.analyze_pmx(self.pmx)
        self.assertIsNone(analysis)
        self.assertIn("analyze()", error)

    def test_analyze_pmxkit_exception_is_caught(self):
        def boom(_path):
            raise RuntimeError("PmxError: 坏文件")

        module = types.SimpleNamespace(analyze=boom)
        with mock.patch.object(report, "_load_pmxkit", return_value=module):
            analysis, error = report.analyze_pmx(self.pmx)
        self.assertIsNone(analysis)
        self.assertIn("pmxkit.analyze 失败", error)
        self.assertIn("坏文件", error)

    def test_analyze_non_dict_result(self):
        module = types.SimpleNamespace(analyze=lambda _path: ["not", "dict"])
        with mock.patch.object(report, "_load_pmxkit", return_value=module):
            analysis, error = report.analyze_pmx(self.pmx)
        self.assertIsNone(analysis)
        self.assertIn("不是 JSON 对象", error)


if __name__ == "__main__":
    unittest.main()
