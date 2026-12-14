# -*- coding: utf-8 -*-
"""夹具回归：samples/ 里每一个 .lcard 的校验结论必须与 SPEC §8.5 一致。

覆盖 12 个 .lcard（正向 2 个 + 旧卡 2 个 + 反例 8 个）和 1 个素材目录。
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import api  # noqa: E402
from core import errors, rules  # noqa: E402

#: SPEC §8.5 的夹具期望表（ok / parsable / importable + 必须出现的码）
EXPECTED = {
    "minimal.lcard": {
        "ok": True,
        "parsable": True,
        "importable": True,
        "codes": (),
        "no_error_or_warning": True,
    },
    "legacy-v1-no-voice.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E3006",),
    },
    "legacy-v1-with-vits.lcard": {
        "ok": True,
        "parsable": True,
        "importable": True,
        "codes": ("I2003", "W3003"),
        "no_error": True,
    },
    "broken/missing-manifest.lcard": {
        "ok": False,
        "parsable": False,
        "importable": False,
        "codes": ("E1002",),
    },
    "broken/nested-two-levels.lcard": {
        "ok": False,
        "parsable": False,
        "importable": False,
        "codes": ("E1003",),
    },
    "broken/wrapped-one-level.lcard": {
        "ok": True,
        "parsable": True,
        "importable": True,
        "codes": ("W1006",),
        "no_error": True,
    },
    "broken/backslash-name.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E1004",),
    },
    "broken/traversal.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E6003", "E1008"),
    },
    "broken/bad-id.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E2006",),
    },
    "broken/v2-no-voice.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E3006",),
    },
    "broken/missing-texture.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E4004",),
    },
    "broken/case-mismatch.lcard": {
        "ok": False,
        "parsable": True,
        "importable": False,
        "codes": ("E4012",),
    },
}


def _discover_lcards():
    found = []
    for path in sorted(H.SAMPLES.rglob("*.lcard")):
        found.append(path.relative_to(H.SAMPLES).as_posix())
    return found


class SampleCardTests(unittest.TestCase):
    """samples 下每个 .lcard 都必须与期望表一致。"""

    def test_fixture_count_and_coverage(self):
        found = _discover_lcards()
        self.assertEqual(
            len(found),
            12,
            "samples 里的 .lcard 数量变了（期望 12，实际 %d）：%s" % (len(found), found),
        )
        self.assertEqual(sorted(found), sorted(EXPECTED), "有夹具没有写进期望表")

    def test_each_sample_matches_spec(self):
        for name in sorted(EXPECTED):
            expectation = EXPECTED[name]
            with self.subTest(sample=name):
                report = api.validate(str(H.sample(*name.split("/"))), mode="lcard")
                self.assertEqual(report["ok"], expectation["ok"], "%s ok" % name)
                self.assertEqual(report["parsable"], expectation["parsable"], "%s parsable" % name)
                self.assertEqual(
                    report["importable"], expectation["importable"], "%s importable" % name
                )
                actual = H.codes(report)
                for code in expectation["codes"]:
                    self.assertIn(code, actual, "%s 缺少 %s，实际 %s" % (name, code, actual))
                if expectation.get("no_error"):
                    self.assertEqual(H.codes_of_level(report, "error"), [], "%s 不应有 error" % name)
                if expectation.get("no_error_or_warning"):
                    self.assertEqual(H.codes_of_level(report, "error"), [], "%s 不应有 error" % name)
                    self.assertEqual(
                        H.codes_of_level(report, "warning"), [], "%s 不应有 warning" % name
                    )

    def test_minimal_is_importable(self):
        report = api.validate(str(H.sample("minimal.lcard")))
        self.assertTrue(report["ok"])
        self.assertTrue(report["parsable"])
        self.assertTrue(report["importable"])
        self.assertIsNotNone(report["normalized_manifest"])
        self.assertEqual(report["normalized_manifest"]["contents"]["lines"], "vits/lines.json")
        self.assertEqual(report["normalized_manifest"]["contents"]["persona"], "persona.txt")

    def test_legacy_no_voice_is_readable_but_not_importable(self):
        report = api.validate(str(H.sample("legacy-v1-no-voice.lcard")))
        self.assertTrue(report["parsable"], "v1 无语音卡结构完整，必须可解析")
        self.assertFalse(report["importable"], "当前 App 强制 voice，不可导入")
        self.assertIn("E3006", H.codes(report))
        self.assertEqual(report["normalized_manifest"]["source_version"], 1)
        self.assertFalse(report["normalized_manifest"]["contents"]["voice"]["present"])

    def test_minimal_src_directory_mode(self):
        report = api.validate(str(H.minimal_src()), mode="dir")
        self.assertTrue(report["ok"], H.codes(report))
        self.assertTrue(report["parsable"])
        self.assertTrue(report["importable"])
        self.assertEqual(report["normalized_manifest"]["contents"]["lines"], "vits/lines.json")
        self.assertEqual(
            report["normalized_manifest"]["contents"]["voice"]["sampleRate"],
            22050,
            "目录模式必须从 vits/meta.json 读 sample_rate",
        )

    def test_auto_mode_detects_file_and_directory(self):
        by_file = api.validate(str(H.sample("minimal.lcard")))
        by_dir = api.validate(str(H.minimal_src()))
        self.assertTrue(by_file["ok"])
        self.assertTrue(by_dir["ok"])

    def test_report_shape(self):
        for name in ("minimal.lcard", "broken/missing-manifest.lcard"):
            report = api.validate(str(H.sample(*name.split("/"))))
            self.assertEqual(
                set(report), {"ok", "parsable", "importable", "issues", "normalized_manifest"}
            )
            self.assertIsInstance(report["ok"], bool)
            self.assertIsInstance(report["parsable"], bool)
            self.assertIsInstance(report["importable"], bool)
            self.assertIsInstance(report["issues"], list)
            for item in report["issues"]:
                self.assertEqual(
                    set(item), {"code", "level", "path", "message", "hint"}
                )
                self.assertIn(item["level"], ("error", "warning", "info"))
                self.assertIn(item["code"], errors.ERRORS)
                self.assertEqual(errors.ERRORS[item["code"]].level, item["level"])
                self.assertTrue(item["message"])
                self.assertNotIn("{", item["message"], "文案占位符没有替换：%s" % item["message"])

    def test_issue_order_follows_spec(self):
        """report.issues 必须按 §6.4 的规则执行顺序排列（GUI 再按级别重排）。"""
        report = api.validate(str(H.sample("legacy-v1-with-vits.lcard")))
        order = {code: index for index, code in enumerate(rules.ALL_RULE_CODES)}
        indices = [order[code] for code in H.codes(report)]
        self.assertEqual(
            indices, sorted(indices), "issues 顺序应与 §6.4 执行顺序一致：%s" % H.codes(report)
        )

    def test_same_level_sorted_for_display(self):
        """GUI/CLI 展示顺序：error → warning → info，同级按 code 升序（SPEC §9.4）。"""
        import cli

        report = api.validate(str(H.sample("legacy-v1-no-voice.lcard")))
        ordered = cli._sorted_issues(report["issues"])  # noqa: SLF001
        levels = [item["level"] for item in ordered]
        weights = {"error": 0, "warning": 1, "info": 2}
        self.assertEqual([weights[level] for level in levels], sorted(weights[level] for level in levels))
        for level in set(levels):
            codes_in_level = [item["code"] for item in ordered if item["level"] == level]
            self.assertEqual(codes_in_level, sorted(codes_in_level))

    def test_errors_table_is_complete(self):
        errors.verify_table()
        # 旧 96 条 SPEC 码不动；CardStudio 2.0 追加卡 v3 的 9 条；2.2 追加语言 4 条
        self.assertEqual(len(errors.LEGACY_SPEC_CODES), 96, "旧 96 条校验码不得增减")
        self.assertEqual(len(errors.V3_CODES), 9, "v3 追加 9 条（E8001–E8006 / W8001–W8002 / I8001）")
        self.assertEqual(
            len(errors.LANGUAGE_CODES), 4, "语言追加 4 条（E8101 / E8103 / E8104 / W8102）"
        )
        self.assertEqual(sorted(errors.LANGUAGE_CODES), ["E8101", "E8103", "E8104", "W8102"])
        self.assertEqual(len(errors.ERROR_CODES), 68)
        self.assertEqual(len(errors.WARNING_CODES), 28)
        self.assertEqual(len(errors.INFO_CODES), 13)
        self.assertEqual(len(errors.SPEC_CODES), 109)
        self.assertEqual(len(errors.PACK_CODES), 5)
        self.assertEqual(len(errors.ALL_CODES), 114)

    def test_rule_table_is_complete(self):
        self.assertEqual(
            len(rules.RULE_FUNCTIONS), 109, "规则函数应为 109 个（旧 96 + v3 9 + 语言 4）"
        )
        self.assertEqual(len(set(rules.ALL_RULE_CODES)), 109, "规则码不得重复")
        self.assertEqual(set(rules.ALL_RULE_CODES), set(errors.SPEC_CODES), "码表与函数必须一一对应")


if __name__ == "__main__":
    unittest.main()
