# -*- coding: utf-8 -*-
"""CardStudio 2.2 角色语言校验（CARDSTUDIO_REQUEST_v2.2 §1）。

覆盖：语音/文本判定、analyze_card、E8101、W8102、E8103、E8104、无 voice 不判、
v3 manifest.language / report.json.language、CLI ``pack --language``、v2 旧卡不受影响。
"""

import json
import os
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
import _v3_helpers as V  # noqa: E402
from core import api, constants, language as L, manifest, report, rules  # noqa: E402

CLI = os.path.join(_ROOT, "cli.py")

#: 真实 HK416 / Open JTalk 的 52 个 symbols（与 _cards/hk416/vits/meta.json 一致）
HK416_SYMBOLS = [
    "_", ",", ".", "!", "?", "-", "~", "…",
    "A", "E", "I", "N", "O", "Q", "U",
    "a", "b", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p",
    "r", "s", "t", "u", "v", "w", "y", "z",
    "ʃ", "ʧ", "ʦ", "ɯ", "ɹ", "ə", "ɥ", "⁼", "ʰ", "`", "→", "↓", "↑", " ",
]

_ZH_INITIALS = "b p m f d t n l g k h j q x zh ch sh r z c s y w".split()
_ZH_FINALS = (
    "a o e i u v ü ai ei ao ou an en ang eng ong er "
    "ia ie iao iu ian in iang ing iong "
    "ua uo uai ui uan un uang ueng "
    "ve üe van üan vn ün"
).split()


def zh_symbols():
    """合成中文拼音音素表：声母 + 带 1–5 声调的韵母 + 标点/blank。"""
    return (
        ["_", ",", ".", "!", "?", "-", "~", "…", " "]
        + list(_ZH_INITIALS)
        + ["%s%d" % (final, tone) for final in _ZH_FINALS for tone in range(1, 6)]
    )


def voice_meta(symbols, g2p=None, **extra):
    meta = {
        "engine": "vits-mobile/v1",
        "name": "Language Test",
        "sample_rate": 22050,
        "hop_length": 256,
        "add_blank": True,
        "n_speakers": 1,
        "speakers": [{"name": "tester", "id": 0}],
        "symbols": list(symbols),
        "model_text2dur": "text2dur.ms",
        "model_mel2wav": "mel2wav.ms",
        "duration_mode": "builtin",
    }
    if g2p is not None:
        meta["g2p_type"] = g2p
    meta.update(extra)
    return meta


def ja_meta(**extra):
    return voice_meta(HK416_SYMBOLS, "ja-kana-dict", **extra)


def zh_meta(**extra):
    return voice_meta(zh_symbols(), "zh-pinyin-dict", **extra)


def unknown_meta(**extra):
    """合法 JSON / 非空 symbols，但既不是拼音也不是 Open JTalk（无 g2p_type）。"""
    return voice_meta(["_", "a", "b", "c"], None, **extra)


ZH_PERSONA = (
    "你是一位温和耐心的中文助手，名字叫小岚。\n"
    "请始终使用简体中文回答，语气自然亲切，不要夹杂其他语言。"
)
ZH_LINE_ITEMS = [
    ("greet", "你好，很高兴认识你，今天有什么想聊的吗？"),
    ("thanks", "谢谢你的关心，我会一直陪在你身边的。"),
    ("bye", "再见，愿你今天过得开心顺利。"),
]
JA_PERSONA = (
    "あなたは日本語で話すテスト用のキャラクターです。\n"
    "返事は必ず日本語で、短く元気に答えてください。"
)
JA_LINE_ITEMS = [
    ("hello", "こんにちは、今日もいい天気ですね。"),
    ("bye", "またね、お疲れ様でした。"),
]


def lines_doc(items):
    return {
        "model": "language-test",
        "sample_rate": 22050,
        "lines": [{"key": key, "text": text} for key, text in items],
    }


def zh_lines():
    return lines_doc(ZH_LINE_ITEMS)


def ja_lines():
    return lines_doc(JA_LINE_ITEMS)


_UNSET = object()


class VoiceLanguageTests(unittest.TestCase):
    def test_hk416_symbols_are_ja(self):
        self.assertEqual(L.detect_voice_language({"symbols": list(HK416_SYMBOLS)}), "ja")
        self.assertEqual(L.detect_voice_language(ja_meta()), "ja")
        # symbols 权威：g2p_type 写 zh 也不改变结论
        self.assertEqual(
            L.detect_voice_language({"symbols": list(HK416_SYMBOLS), "g2p_type": "zh-pinyin-dict"}),
            "ja",
        )

    def test_zh_pinyin_symbols_are_zh(self):
        self.assertEqual(L.detect_voice_language({"symbols": zh_symbols()}), "zh")
        self.assertEqual(L.detect_voice_language(zh_meta()), "zh")
        # 示例里的音节级写法：ma1 / de5 / nü3 / v2
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "ma1", "de5", "nü3"]}), "zh"
        )
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "a1", "a2", "v2"]}), "zh")
        # 符号表同时含声调与日文记号时，声调优先（zh 不得判成 ja）
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "a1", "a2", "a3", "ʃ"]}), "zh"
        )

    def test_tone_thresholds(self):
        # 2 个声调符号、16 个含字母 symbol → 2/16=0.125 < 0.15，且数量 < 3 → other
        two_tones = ["_", "a1", "a2"] + list("bpmfdtnlgkhjqx")
        self.assertEqual(L.detect_voice_language({"symbols": two_tones}), "other")
        # 第 3 个声调符号 → 数量达到 3 → zh
        three_tones = two_tones + ["a3"]
        self.assertEqual(L.detect_voice_language({"symbols": three_tones}), "zh")

    def test_garbage_or_empty_is_other(self):
        for meta in (
            None,
            {},
            [],
            "ja",
            {"symbols": None},
            {"symbols": "a1 a2 a3"},
            {"symbols": []},
            {"symbols": ["_", ",", ".", "!"]},
            {"symbols": ["_", "a"]},
            {"symbols": [1, 2, 3]},
            {"symbols": ["_", "a"], "g2p_type": "xx-unknown"},
        ):
            with self.subTest(meta=meta):
                self.assertEqual(L.detect_voice_language(meta), "other")

    def test_kana_and_openjtalk_tokens_are_ja(self):
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "あ", "い"]}), "ja")
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "ア", "ン"]}), "ja")
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "a", "i", "cl", "pau"]}), "ja")
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "N", "Q", "a"]}), "ja")
        self.assertEqual(L.detect_voice_language({"symbols": ["_", "ə", "a"]}), "ja")

    def test_g2p_type_fallback_only_for_ambiguous_symbols(self):
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "a", "b"], "g2p_type": "ja-kana-dict"}), "ja"
        )
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "a", "b"], "g2p_type": "zh-pinyin-dict"}),
            "zh",
        )
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "a", "b"], "g2p_type": "zh"}),
            "zh",
        )
        self.assertEqual(
            L.detect_voice_language({"symbols": ["_", "a", "b"], "g2p_type": "openjtalk"}),
            "ja",
        )
        # symbols 缺失/空 → 直接 other，不回落 g2p_type
        self.assertEqual(
            L.detect_voice_language({"symbols": [], "g2p_type": "ja-kana-dict"}), "other"
        )
        self.assertEqual(
            L.detect_voice_language({"g2p_type": "zh-pinyin-dict"}), "other"
        )
        # symbols 认出来了 → 以 symbols 为准，g2p_type 冲突无效
        self.assertEqual(
            L.detect_voice_language({"symbols": zh_symbols(), "g2p_type": "ja-kana-dict"}), "zh"
        )
        self.assertEqual(
            L.detect_voice_language({"symbols": list(HK416_SYMBOLS), "g2p_type": "zh-pinyin-dict"}),
            "ja",
        )


class TextLanguageTests(unittest.TestCase):
    def test_japanese_text_is_ja(self):
        self.assertEqual(L.detect_text_language("こんにちは、今日はいい天気ですね。"), "ja")
        self.assertEqual(L.detect_text_language(JA_PERSONA), "ja")
        self.assertEqual(
            L.detect_text_language("\n".join(text for _key, text in JA_LINE_ITEMS)), "ja"
        )

    def test_chinese_text_is_zh(self):
        self.assertEqual(L.detect_text_language("你好，欢迎来到卡牌工作室，今天天气很好。"), "zh")
        self.assertEqual(L.detect_text_language(ZH_PERSONA), "zh")
        self.assertEqual(
            L.detect_text_language("\n".join(text for _key, text in ZH_LINE_ITEMS)), "zh"
        )

    def test_empty_english_digits_are_other(self):
        for text in (None, "", "   \n", "hello world", "1234567890", "!!! ... ？！", "abc 日本語"):
            with self.subTest(text=text):
                note = "" if text != "abc 日本語" else "（3 个汉字，不足 5）"
                self.assertEqual(L.detect_text_language(text), "other", note)

    def test_kana_ratio_thresholds(self):
        # kana 3 / (3+17) = 0.15 → ja
        self.assertEqual(L.detect_text_language("あいう" + "漢" * 17), "ja")
        # kana 2 / (2+18) = 0.10，且不满足 <0.02 → other
        self.assertEqual(L.detect_text_language("あい" + "漢" * 18), "other")
        # kana 0、汉字 4 → other；汉字 5 → zh
        self.assertEqual(L.detect_text_language("漢字漢字"), "other")
        self.assertEqual(L.detect_text_language("漢字漢字漢"), "zh")

    def test_kanji_count_ignores_latin_and_punctuation(self):
        self.assertEqual(L.detect_text_language("abc，123。hello! " + "中文测试角色" + " 你好"), "zh")


class AnalyzeCardTests(unittest.TestCase):
    def test_consistent_all_ja(self):
        result = L.analyze_card(
            ja_meta(), JA_PERSONA, "\n".join(text for _key, text in JA_LINE_ITEMS)
        )
        self.assertEqual(
            result,
            {"voice": "ja", "persona": "ja", "lines": "ja", "consistent": True, "declared": None},
        )

    def test_inconsistent_voice_ja_persona_zh(self):
        result = L.analyze_card(ja_meta(), ZH_PERSONA, "\n".join(t for _k, t in ZH_LINE_ITEMS))
        self.assertEqual(result["voice"], "ja")
        self.assertEqual(result["persona"], "zh")
        self.assertEqual(result["lines"], "zh")
        self.assertIs(result["consistent"], False)

    def test_other_does_not_take_part(self):
        result = L.analyze_card(ja_meta(), "hello world", "12345")
        self.assertEqual(result["persona"], "other")
        self.assertEqual(result["lines"], "other")
        self.assertIs(result["consistent"], True)
        # voice=other + persona/lines 都是 zh → True
        result = L.analyze_card(unknown_meta(), ZH_PERSONA, "\n".join(t for _k, t in ZH_LINE_ITEMS))
        self.assertEqual(result["voice"], "other")
        self.assertIs(result["consistent"], True)

    def test_persona_and_lines_conflict_without_voice_language(self):
        # voice=other 不参与，但 persona=ja 与 lines=zh 仍然不一致
        result = L.analyze_card(
            unknown_meta(), JA_PERSONA, "\n".join(t for _k, t in ZH_LINE_ITEMS)
        )
        self.assertIs(result["consistent"], False)

    def test_no_voice_is_not_judged(self):
        result = L.analyze_card(None, JA_PERSONA, "\n".join(t for _k, t in ZH_LINE_ITEMS))
        self.assertIsNone(result["voice"])
        self.assertIs(result["consistent"], True)

    def test_declared_only_accepts_known_values(self):
        self.assertEqual(L.analyze_card(ja_meta(), JA_PERSONA, JA_PERSONA, "ja")["declared"], "ja")
        self.assertEqual(L.analyze_card(ja_meta(), JA_PERSONA, JA_PERSONA, "other")["declared"], "other")
        self.assertIsNone(L.analyze_card(ja_meta(), JA_PERSONA, JA_PERSONA, "fr")["declared"])
        self.assertIsNone(L.analyze_card(ja_meta(), JA_PERSONA, JA_PERSONA, 3)["declared"])

    def test_report_language_shape(self):
        analysis = L.analyze_card(ja_meta(), JA_PERSONA, JA_PERSONA, "ja")
        block = L.report_language(analysis)
        self.assertEqual(set(block), {"voice", "persona", "lines", "consistent"})
        self.assertEqual(block["voice"], "ja")
        self.assertIs(block["consistent"], True)
        no_voice = L.report_language(L.analyze_card(None, ZH_PERSONA, ZH_PERSONA))
        self.assertIsNone(no_voice["voice"])


class LanguageValidationBase(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self._seq = 0

    def _next(self, stem="lang"):
        self._seq += 1
        return os.path.join(self.tmp, "%s-%02d.lcard" % (stem, self._seq))

    def make_card(
        self,
        meta=_UNSET,
        persona=ZH_PERSONA,
        lines=None,
        *,
        language=_UNSET,
        remove=(),
        raw_replace=None,
        extra_manifest=None,
    ):
        """合成 v3 卡（有 voice），返回 ``(report, path)``。

        ``meta=_UNSET`` → 默认日文 ja_meta（调用方通常显式传）；
        ``meta=None`` → 不写 vits/meta.json（测缺失）；
        ``language=_UNSET`` → manifest 不写 language 键；否则写入给定值。
        """
        lines_obj = lines if lines is not None else zh_lines()
        manifest_obj = V.v3_baseline_manifest()
        manifest_obj["contents"]["voice"] = {"dir": "vits", "sampleRate": 22050}
        manifest_obj["contents"]["lines"] = "vits/lines.json"
        if language is not _UNSET:
            manifest_obj["language"] = language
        if extra_manifest:
            manifest_obj.update(extra_manifest)
        lines_bytes = json.dumps(lines_obj, ensure_ascii=False).encode("utf-8")
        replace = {
            "persona.txt": persona.encode("utf-8"),
            "lines.json": lines_bytes,
            "vits/lines.json": lines_bytes,
            "vits/text2dur.ms": b"\x00" * 64,
            "vits/mel2wav.ms": b"\x00" * 64,
            "vits/tts/accent_dict.json": b'{"entries": []}',
            "vits/tts/kana_phoneme.json": b"[]",
        }
        if meta is not _UNSET and meta is not None:
            if isinstance(meta, (bytes, bytearray)):
                replace["vits/meta.json"] = bytes(meta)
            else:
                replace["vits/meta.json"] = json.dumps(
                    meta, ensure_ascii=False, indent=2
                ).encode("utf-8")
        if raw_replace:
            replace.update(raw_replace)
        path = self._next()
        V.make_v3_card(
            path, manifest_obj=manifest_obj, replace=replace, remove=list(remove)
        )
        return api.validate(path), path


class LanguageIssueTests(LanguageValidationBase):
    def codes(self, report):
        return [item["code"] for item in report.get("issues", [])]

    def issues_of(self, report, code):
        return [item for item in report.get("issues", []) if item["code"] == code]

    # -- E8101 ---------------------------------------------------------------

    def test_e8101_voice_ja_persona_zh(self):
        report, _path = self.make_card(meta=ja_meta(), persona=ZH_PERSONA, lines=zh_lines())
        self.assertFalse(report["ok"])
        self.assertFalse(report["importable"])
        self.assertIn("E8101", self.codes(report))
        item = self.issues_of(report, "E8101")[0]
        self.assertEqual(item["level"], "error")
        self.assertIn("voice=ja", item["message"])
        self.assertIn("persona=zh", item["message"])
        self.assertIn("lines=zh", item["message"])
        self.assertNotIn("{", item["message"])
        self.assertEqual(
            report["language"],
            {
                "voice": "ja",
                "persona": "zh",
                "lines": "zh",
                "consistent": False,
                "declared": None,
            },
        )

    def test_e8101_voice_zh_persona_ja(self):
        report, _path = self.make_card(meta=zh_meta(), persona=JA_PERSONA, lines=ja_lines())
        self.assertIn("E8101", self.codes(report))
        message = self.issues_of(report, "E8101")[0]["message"]
        self.assertIn("voice=zh", message)
        self.assertIn("persona=ja", message)
        self.assertIn("lines=ja", message)

    def test_e8101_lines_only_mismatch(self):
        report, _path = self.make_card(meta=ja_meta(), persona=JA_PERSONA, lines=zh_lines())
        self.assertIn("E8101", self.codes(report))
        message = self.issues_of(report, "E8101")[0]["message"]
        self.assertIn("voice=ja", message)
        self.assertIn("persona=ja", message)
        self.assertIn("lines=zh", message)
        self.assertIs(report["language"]["consistent"], False)

    def test_e8101_is_suppressed_by_e3009_like_existing_semantics(self):
        # meta 缺失 → voice 标 other（W8102），不因 other 误报 E8101
        report, _path = self.make_card(meta=None, persona=ZH_PERSONA, lines=zh_lines())
        self.assertNotIn("E8101", self.codes(report))
        self.assertEqual(report["language"]["voice"], "other")
        self.assertIs(report["language"]["consistent"], True)

    def test_consistent_cards_have_no_language_issues(self):
        report, _path = self.make_card(meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines())
        self.assertTrue(report["ok"], self.codes(report))
        for code in ("E8101", "E8103", "E8104", "W8102"):
            self.assertNotIn(code, self.codes(report))
        self.assertEqual(report["language"]["voice"], "ja")
        self.assertIs(report["language"]["consistent"], True)

    # -- W8102 ---------------------------------------------------------------

    def test_w8102_unrecognized_symbols_is_warning_only(self):
        report, _path = self.make_card(meta=unknown_meta(), persona=ZH_PERSONA, lines=zh_lines())
        self.assertTrue(report["ok"], self.codes(report))
        self.assertTrue(report["importable"], "W8102 不阻止出卡")
        self.assertEqual(self.codes_of_level(report, "error"), [])
        self.assertIn("W8102", self.codes(report))
        item = self.issues_of(report, "W8102")[0]
        self.assertEqual(item["level"], "warning")
        self.assertIn("other", item["message"])
        self.assertEqual(report["language"]["voice"], "other")
        self.assertEqual(report["language"]["persona"], "zh")
        self.assertEqual(report["language"]["lines"], "zh")
        self.assertIs(report["language"]["consistent"], True)
        self.assertNotIn("E8101", self.codes(report))

    def test_w8102_meta_missing(self):
        report, _path = self.make_card(meta=None, persona=ZH_PERSONA, lines=zh_lines())
        codes = self.codes(report)
        self.assertIn("W8102", codes)
        self.assertIn("E3009", codes, "meta.json 缺失仍是既有的 E3009")
        self.assertEqual(report["language"]["voice"], "other")

    def test_w8102_meta_invalid_json(self):
        report, _path = self.make_card(meta=b"{not json", persona=ZH_PERSONA, lines=zh_lines())
        codes = self.codes(report)
        self.assertIn("W8102", codes)
        self.assertIn("E3010", codes)
        self.assertEqual(report["language"]["voice"], "other")

    def test_w8102_symbols_empty_or_missing(self):
        meta_empty = voice_meta([], None)
        report, _path = self.make_card(meta=meta_empty, persona=ZH_PERSONA, lines=zh_lines())
        self.assertIn("W8102", self.codes(report))
        self.assertIn("E5002", self.codes(report))
        meta_missing = ja_meta()
        meta_missing.pop("symbols")
        report, _path = self.make_card(meta=meta_missing, persona=ZH_PERSONA, lines=zh_lines())
        self.assertIn("W8102", self.codes(report))
        self.assertIn("E3011", self.codes(report))

    def test_g2p_type_fallback_in_validation(self):
        meta = voice_meta(["_", "a", "b"], "ja-kana-dict")
        report, _path = self.make_card(meta=meta, persona=JA_PERSONA, lines=ja_lines())
        self.assertNotIn("W8102", self.codes(report))
        self.assertEqual(report["language"]["voice"], "ja")
        self.assertTrue(report["ok"], self.codes(report))

    # -- E8103 / E8104 -------------------------------------------------------

    def test_e8103_declared_zh_with_ja_voice(self):
        report, _path = self.make_card(
            meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines(), language="zh"
        )
        self.assertFalse(report["ok"])
        self.assertIn("E8103", self.codes(report))
        self.assertNotIn("E8101", self.codes(report), "voice/persona/lines 本身一致")
        item = self.issues_of(report, "E8103")[0]
        self.assertIn("manifest.language=zh", item["message"])
        self.assertIn("voice=ja", item["message"])
        self.assertEqual(report["language"]["declared"], "zh")

    def test_e8103_declared_other_with_known_voice(self):
        report, _path = self.make_card(
            meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines(), language="other"
        )
        self.assertIn("E8103", self.codes(report))

    def test_e8103_not_reported_when_matching(self):
        report, _path = self.make_card(
            meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines(), language="ja"
        )
        self.assertTrue(report["ok"], self.codes(report))
        self.assertNotIn("E8103", self.codes(report))
        self.assertEqual(report["language"]["declared"], "ja")

    def test_e8103_not_reported_when_voice_unknown(self):
        report, _path = self.make_card(
            meta=unknown_meta(), persona=ZH_PERSONA, lines=zh_lines(), language="ja"
        )
        self.assertNotIn("E8103", self.codes(report), "voice=other 时无法判定冲突")
        self.assertIn("W8102", self.codes(report))
        self.assertTrue(report["ok"], self.codes(report))

    def test_e8104_invalid_declared_value(self):
        report, _path = self.make_card(
            meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines(), language="fr"
        )
        self.assertFalse(report["ok"])
        self.assertIn("E8104", self.codes(report))
        self.assertNotIn("E8103", self.codes(report), "非法值只报 E8104")
        self.assertIn("fr", self.issues_of(report, "E8104")[0]["message"])
        self.assertIsNone(report["language"]["declared"])

    def test_e8104_non_string_declared_value(self):
        report, _path = self.make_card(
            meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines(), language=["ja"]
        )
        self.assertIn("E8104", self.codes(report))

    def test_no_declared_language_is_fine(self):
        report, _path = self.make_card(meta=ja_meta(), persona=JA_PERSONA, lines=ja_lines())
        self.assertTrue(report["ok"], self.codes(report))
        self.assertIsNone(report["language"]["declared"])
        self.assertNotIn("E8103", self.codes(report))
        self.assertNotIn("E8104", self.codes(report))

    # -- 无 voice / v2 旧卡 ---------------------------------------------------

    def test_v3_without_voice_reports_no_language_issues(self):
        path = self._next()
        V.make_v3_card(path)  # 基线 v3：无 voice（中文 persona/lines），有 pmx
        report = api.validate(path)
        self.assertTrue(report["ok"], self.codes(report))
        for code in ("E8101", "E8103", "E8104", "W8102"):
            self.assertNotIn(code, self.codes(report))
        language = report["language"]
        self.assertIsNone(language["voice"])
        self.assertEqual(language["persona"], "zh")
        self.assertEqual(language["lines"], "other")  # “你好”只有 2 个汉字
        self.assertIs(language["consistent"], True)

    def test_v3_without_voice_declared_is_not_conflicted(self):
        manifest_obj = V.v3_baseline_manifest()
        manifest_obj["language"] = "ja"
        path = self._next()
        V.make_v3_card(path, manifest_obj=manifest_obj)
        report = api.validate(path)
        self.assertTrue(report["ok"], self.codes(report))
        self.assertNotIn("E8103", self.codes(report))
        self.assertEqual(report["language"]["declared"], "ja")

    def test_v2_cards_are_not_language_checked(self):
        manifest_obj = H.default_manifest()
        files = H.base_files()
        files["persona.txt"] = ZH_PERSONA.encode("utf-8")
        files["lines.json"] = json.dumps(zh_lines(), ensure_ascii=False).encode("utf-8")
        files["vits/lines.json"] = files["lines.json"]
        path = self._next("v2")
        H.make_card(path, manifest_obj=manifest_obj, files=files)
        report = api.validate(path)
        # v2 的 ja 语音 + 中文 persona/lines：不报语言类问题，报告里也没有 language 键
        for code in ("E8101", "E8103", "E8104", "W8102"):
            self.assertNotIn(code, self.codes(report))
        self.assertNotIn("language", report)
        self.assertTrue(report["ok"], self.codes(report))

    def codes_of_level(self, report, level):
        return [item["code"] for item in report.get("issues", []) if item["level"] == level]


def _write_source(dest, meta, persona=ZH_PERSONA, lines=None):
    """写一个 v3 素材目录（纯语音/文字，无 anim）：persona / lines / vits 三件套。"""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    (root / "persona.txt").write_bytes(persona.encode("utf-8"))
    doc = lines if lines is not None else zh_lines()
    lines_bytes = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    (root / "lines.json").write_bytes(lines_bytes)
    vits = root / "vits"
    (vits / "tts").mkdir(parents=True, exist_ok=True)
    (vits / "text2dur.ms").write_bytes(b"\x00" * 1024)
    (vits / "mel2wav.ms").write_bytes(b"\x00" * 1024)
    if isinstance(meta, (bytes, bytearray)):
        (vits / "meta.json").write_bytes(bytes(meta))
    else:
        (vits / "meta.json").write_bytes(
            json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
        )
    (vits / "tts" / "accent_dict.json").write_bytes(b'{"entries": []}')
    (vits / "tts" / "kana_phoneme.json").write_bytes(b"[]")
    return str(root)


class LanguageReportTests(unittest.TestCase):
    def test_build_report_includes_language_block_only_when_given(self):
        analysis = {"voice": "zh", "persona": "zh", "lines": "zh", "consistent": True, "declared": None}
        payload = report.build_report({}, "x.pmx", 1, language=analysis)
        self.assertEqual(
            payload["language"],
            {"voice": "zh", "persona": "zh", "lines": "zh", "consistent": True},
        )
        self.assertEqual(
            set(payload["language"]), {"voice", "persona", "lines", "consistent"}
        )
        self.assertNotIn("language", report.build_report({}, "x.pmx", 1))
        minimal = report.minimal_report(language=analysis)
        self.assertEqual(minimal["language"], payload["language"])

    def test_language_values_constant(self):
        self.assertEqual(L.LANGUAGE_VALUES, ("ja", "zh", "other"))
        self.assertIn("language", constants.MANIFEST_KNOWN_KEYS)
        self.assertEqual(rules.RULES_BY_CODE["E8101"].__name__, "check_E8101")
        self.assertEqual(rules.RULES_BY_CODE["W8102"].__name__, "check_W8102")
        self.assertEqual(rules.RULES_BY_CODE["E8103"].__name__, "check_E8103")
        self.assertEqual(rules.RULES_BY_CODE["E8104"].__name__, "check_E8104")


class LanguageManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_normalize_reads_language(self):
        raw = V.v3_baseline_manifest()
        raw["language"] = "zh"
        normalized = manifest.normalize(raw)
        self.assertEqual(normalized["language"], "zh")
        self.assertEqual(manifest.normalize(V.v3_baseline_manifest())["language"], "")

    def test_build_v3_infers_ja_from_minimal_src(self):
        info = manifest.build_manifest_info(str(H.minimal_src()), None, fmt="3")
        self.assertEqual(info["manifest"]["language"], "ja")
        self.assertEqual(info["language"], "ja")

    def test_build_v3_without_voice_is_other(self):
        source = os.path.join(self.tmp, "no-voice")
        os.makedirs(source)
        with open(os.path.join(source, "persona.txt"), "w", encoding="utf-8") as handle:
            handle.write(ZH_PERSONA)
        with open(os.path.join(source, "bg.png"), "wb") as handle:
            handle.write(V.png_header())
        built = manifest.build_manifest(
            source, {"id": "novoice", "name": "NoVoice", "anim": {"type": "image", "model": "bg.png"}}
        )
        self.assertEqual(built["version"], 3)
        self.assertEqual(built["language"], "other")

    def test_build_v2_does_not_write_language(self):
        info = manifest.build_manifest_info(str(H.minimal_src()), None, fmt="2")
        self.assertNotIn("language", info["manifest"])
        built = manifest.build_manifest_info(str(H.minimal_src()), None, fmt="3")["manifest"]
        self.assertEqual(built["language"], "ja")

    def test_build_explicit_language_and_meta_language(self):
        built = manifest.build_manifest(
            str(H.minimal_src()), {"format": "3"}, language="other"
        )
        self.assertEqual(built["language"], "other")
        built = manifest.build_manifest(
            str(H.minimal_src()), {"format": "3", "language": "zh"}
        )
        self.assertEqual(built["language"], "zh")

    def test_build_invalid_explicit_language_raises(self):
        for bad in ("fr", "JA", 3, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    manifest.build_manifest_info(
                        str(H.minimal_src()), None, fmt="3", language=bad
                    )
                with self.assertRaises(ValueError):
                    manifest.build_manifest_info(
                        str(H.minimal_src()), {"language": bad}, fmt="3"
                    )

    def test_build_inherits_source_manifest_language(self):
        source = os.path.join(self.tmp, "unpacked")
        os.makedirs(source)
        with open(os.path.join(source, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {"format": "lcard", "version": 3, "id": "old", "name": "old",
                 "language": "zh", "contents": {"voice": {"dir": "vits"}}},
                handle,
            )
        built = manifest.build_manifest(source, {"id": "new", "name": "new"})
        self.assertEqual(built["version"], 3)
        self.assertEqual(built["language"], "zh", "源 manifest 的显式声明被沿用，交给 E8103 校验")
        # 显式参数优先于源 manifest
        rebuilt = manifest.build_manifest(source, {"id": "new", "name": "new"}, language="other")
        self.assertEqual(rebuilt["language"], "other")


class LanguagePackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)
        self._seq = 0

    def out(self, name="out.lcard"):
        return os.path.join(self.tmp, name)

    def _zip_read(self, path):
        with zipfile.ZipFile(path) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def _minimal_v3_pack(self, language=None):
        self._seq += 1
        out = self.out("minimal-v3-%02d.lcard" % self._seq)
        result = api.pack(
            str(H.minimal_src()),
            out,
            meta={"id": "minimal", "name": "最小测试卡"},
            fmt="3",
            language=language,
        )
        return result, out

    def test_pack_v3_writes_manifest_and_report_language(self):
        result, out = self._minimal_v3_pack()
        self.assertTrue(result["ok"], result.get("error") or result.get("source_report"))
        self.assertIsNone(result["error"])
        table = self._zip_read(out)
        built = json.loads(table["manifest.json"].decode("utf-8"))
        self.assertEqual(built["language"], "ja")
        payload = json.loads(table["report.json"].decode("utf-8"))
        self.assertEqual(
            payload["language"],
            {"voice": "ja", "persona": "ja", "lines": "ja", "consistent": True},
        )
        self.assertEqual(
            result["report_json"]["language"],
            {"voice": "ja", "persona": "ja", "lines": "ja", "consistent": True},
        )
        self.assertEqual(result["report"]["language"]["voice"], "ja")
        self.assertIs(result["report"]["language"]["consistent"], True)
        self.assertEqual(result["report"]["language"]["declared"], "ja")

    def test_pack_v3_zh_filtered_source_writes_zh(self):
        self._seq += 1
        source = _write_source(os.path.join(self.tmp, "src-zh"), zh_meta())
        out = self.out("zh.lcard")
        result = api.pack(
            source,
            out,
            meta={"id": "zhtest", "name": "中文测试"},
            fmt="3",
            language="zh",
        )
        self.assertTrue(result["ok"], result.get("source_report"))
        self.assertEqual(result["manifest_version"], 3)
        table = self._zip_read(out)
        built = json.loads(table["manifest.json"].decode("utf-8"))
        self.assertEqual(built["language"], "zh")
        self.assertNotIn("anim", built["contents"])
        self.assertEqual(set(built["contents"]), {"voice", "persona", "lines"})
        payload = json.loads(table["report.json"].decode("utf-8"))
        self.assertEqual(
            payload["language"],
            {"voice": "zh", "persona": "zh", "lines": "zh", "consistent": True},
        )
        self.assertTrue(result["report"]["ok"], [i["code"] for i in result["report"]["issues"]])
        self.assertEqual(result["report"]["language"]["voice"], "zh")
        self.assertEqual(result["report"]["language"]["persona"], "zh")
        self.assertEqual(result["report"]["language"]["lines"], "zh")
        self.assertEqual(result["report"]["language"]["declared"], "zh")

    def test_pack_v3_zh_source_defaults_to_inferred_zh(self):
        self._seq += 1
        source = _write_source(os.path.join(self.tmp, "src-zh-auto"), zh_meta())
        out = self.out("zh-auto.lcard")
        result = api.pack(source, out, meta={"id": "zhauto", "name": "中文自动"}, fmt="3")
        self.assertTrue(result["ok"], result.get("source_report"))
        table = self._zip_read(out)
        self.assertEqual(json.loads(table["manifest.json"].decode("utf-8"))["language"], "zh")
        self.assertEqual(
            json.loads(table["report.json"].decode("utf-8"))["language"],
            {"voice": "zh", "persona": "zh", "lines": "zh", "consistent": True},
        )

    def test_pack_v3_explicit_conflict_refused_e8103(self):
        self._seq += 1
        source = _write_source(
            os.path.join(self.tmp, "src-zh-conflict"), zh_meta(), persona=ZH_PERSONA, lines=zh_lines()
        )
        out = self.out("conflict.lcard")
        result = api.pack(
            source, out, meta={"id": "conflict", "name": "冲突"}, fmt="3", language="ja"
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("refused"))
        codes = [item["code"] for item in result["source_report"]["issues"]]
        self.assertIn("E8103", codes)
        self.assertFalse(os.path.exists(out), "冲突时拒绝出卡")
        message = [
            item["message"] for item in result["source_report"]["issues"] if item["code"] == "E8103"
        ][0]
        self.assertIn("manifest.language=ja", message)
        self.assertIn("voice=zh", message)

    def test_pack_mismatched_voice_and_persona_refused_e8101(self):
        self._seq += 1
        source = _write_source(os.path.join(self.tmp, "src-mismatch"), ja_meta(), persona=ZH_PERSONA, lines=zh_lines())
        out = self.out("mismatch.lcard")
        result = api.pack(source, out, meta={"id": "mismatch", "name": "不一致"}, fmt="3")
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("refused"))
        codes = [item["code"] for item in result["source_report"]["issues"]]
        self.assertIn("E8101", codes)
        self.assertFalse(os.path.exists(out))
        # 显式声明 ja 也不能绕过 E8101（语音 ja 与中文人格/台词冲突）
        result = api.pack(
            source, out, meta={"id": "mismatch", "name": "不一致"}, fmt="3", language="ja"
        )
        self.assertFalse(result["ok"])
        self.assertIn("E8101", [i["code"] for i in result["source_report"]["issues"]])

    def test_pack_w8102_unknown_symbols_still_succeeds_with_other(self):
        self._seq += 1
        source = _write_source(os.path.join(self.tmp, "src-unknown"), unknown_meta())
        out = self.out("unknown.lcard")
        result = api.pack(source, out, meta={"id": "unknown", "name": "未知语言"}, fmt="3")
        self.assertTrue(result["ok"], result.get("error") or result.get("source_report"))
        codes = [item["code"] for item in result["report"]["issues"]]
        self.assertIn("W8102", codes)
        self.assertNotIn("E8101", codes)
        table = self._zip_read(out)
        built = json.loads(table["manifest.json"].decode("utf-8"))
        self.assertEqual(built["language"], "other")
        payload = json.loads(table["report.json"].decode("utf-8"))
        self.assertEqual(
            payload["language"],
            {"voice": "other", "persona": "zh", "lines": "zh", "consistent": True},
        )

    def test_pack_v2_never_writes_language(self):
        out = self.out("v2.lcard")
        result = api.pack(str(H.minimal_src()), out, meta={"id": "minimal", "name": "最小测试卡"})
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["manifest_version"], 2)
        table = self._zip_read(out)
        self.assertNotIn("language", json.loads(table["manifest.json"].decode("utf-8")))
        self.assertNotIn("report.json", table)
        self.assertIsNone(result["report_json"])

    def test_pack_v3_without_voice_language_is_other(self):
        """纯 3D v3 卡（无 voice）：不判语言，但 manifest.language 写 other。"""
        self._seq += 1
        source = V.make_v3_source(os.path.join(self.tmp, "src-v3-novoice"))
        out = self.out("novoice.lcard")
        from unittest import mock
        from core import report as report_mod

        with mock.patch.object(report_mod, "_load_pmxkit", return_value=None):
            result = api.pack(source, out, meta={"id": "novoice", "name": "NoVoice"})
        self.assertTrue(result["ok"], result.get("source_report"))
        table = self._zip_read(out)
        self.assertEqual(json.loads(table["manifest.json"].decode("utf-8"))["language"], "other")
        payload = json.loads(table["report.json"].decode("utf-8"))
        self.assertIsNone(payload["language"]["voice"])
        self.assertIs(payload["language"]["consistent"], True)
        codes = [item["code"] for item in result["report"]["issues"]]
        for code in ("E8101", "E8103", "E8104", "W8102"):
            self.assertNotIn(code, codes)

    def test_validate_source_dir_with_explicit_language(self):
        self._seq += 1
        source = _write_source(os.path.join(self.tmp, "src-dir"), zh_meta())
        report_ok = api.validate(source, fmt="3", language="zh")
        self.assertTrue(report_ok["ok"], [i["code"] for i in report_ok["issues"]])
        self.assertEqual(report_ok["language"]["voice"], "zh")
        report_bad = api.validate(source, fmt="3", language="ja")
        self.assertFalse(report_bad["ok"])
        self.assertIn("E8103", [i["code"] for i in report_bad["issues"]])


def run_cli(*args):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, CLI] + list(args),
        cwd=_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class LanguageCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_pack_language_zh_writes_manifest_and_report(self):
        source = _write_source(os.path.join(self.tmp, "src"), zh_meta())
        out = os.path.join(self.tmp, "zh-cli.lcard")
        completed = run_cli(
            "pack", source, "-o", out, "--format", "3", "--id", "zhcli", "--name", "中文 CLI",
            "--language", "zh", "--json",
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        data = json.loads(completed.stdout)
        self.assertTrue(data["ok"], data.get("source_report"))
        with zipfile.ZipFile(out) as archive:
            built = json.loads(archive.read("manifest.json").decode("utf-8"))
            payload = json.loads(archive.read("report.json").decode("utf-8"))
        self.assertEqual(built["language"], "zh")
        self.assertEqual(
            payload["language"],
            {"voice": "zh", "persona": "zh", "lines": "zh", "consistent": True},
        )
        self.assertEqual(data["report"]["language"]["declared"], "zh")

    def test_pack_language_conflict_refused_e8103(self):
        source = _write_source(os.path.join(self.tmp, "src-ja"), ja_meta(), persona=JA_PERSONA, lines=ja_lines())
        out = os.path.join(self.tmp, "conflict-cli.lcard")
        completed = run_cli(
            "pack", source, "-o", out, "--format", "3", "--id", "jaconflict",
            "--language", "zh", "--json",
        )
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        data = json.loads(completed.stdout)
        self.assertFalse(data["ok"])
        self.assertTrue(data.get("refused"))
        codes = [item["code"] for item in data["source_report"]["issues"]]
        self.assertIn("E8103", codes)
        self.assertFalse(os.path.exists(out))
        message = [item["message"] for item in data["source_report"]["issues"] if item["code"] == "E8103"][0]
        self.assertIn("voice=ja", message)
        self.assertIn("manifest.language=zh", message)

    def test_pack_human_output_on_language_conflict_mentions_e8103(self):
        source = _write_source(os.path.join(self.tmp, "src-ja2"), ja_meta(), persona=JA_PERSONA, lines=ja_lines())
        out = os.path.join(self.tmp, "conflict-human.lcard")
        completed = run_cli(
            "pack", source, "-o", out, "--format", "3", "--id", "jaconflict2", "--language", "zh"
        )
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        self.assertIn("E8103", completed.stdout)
        self.assertIn("manifest.language=zh", completed.stdout)
        self.assertIn("未生成 .lcard", completed.stdout)

    def test_pack_invalid_language_choice_is_usage_error(self):
        completed = run_cli(
            "pack", str(H.minimal_src()), "-o", os.path.join(self.tmp, "x.lcard"), "--language", "fr"
        )
        self.assertEqual(completed.returncode, 2)

    def test_validate_prints_language_line_and_json(self):
        out = os.path.join(self.tmp, "v3-cli.lcard")
        packed = run_cli(
            "pack", str(H.minimal_src()), "-o", out, "--format", "3", "--id", "minimal",
            "--name", "最小测试卡", "--json",
        )
        self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
        human = run_cli("validate", out)
        self.assertEqual(human.returncode, 0, human.stdout + human.stderr)
        self.assertIn("语言：voice=ja persona=ja lines=ja consistent=True", human.stdout)
        payload = run_cli("validate", out, "--json")
        self.assertEqual(payload.returncode, 0, payload.stdout + payload.stderr)
        data = json.loads(payload.stdout)
        self.assertEqual(data["language"]["voice"], "ja")
        self.assertEqual(data["language"]["persona"], "ja")
        self.assertEqual(data["language"]["lines"], "ja")
        self.assertIs(data["language"]["consistent"], True)
        self.assertEqual(data["language"]["declared"], "ja")
        self.assertEqual(
            set(data), {"ok", "parsable", "importable", "issues", "normalized_manifest", "language"}
        )

    def test_validate_reports_e8101_detail_in_human_output(self):
        out = os.path.join(self.tmp, "mismatch-human.lcard")
        # 先绕过 pack 的拒绝，直接合成一张带 E8101 的 v3 卡
        meta = ja_meta()
        files = V.v3_baseline_files()
        lines_bytes = json.dumps(zh_lines(), ensure_ascii=False).encode("utf-8")
        meta_bytes = json.dumps(meta, ensure_ascii=False).encode("utf-8")
        table = dict(files)
        table["persona.txt"] = ZH_PERSONA.encode("utf-8")
        table["lines.json"] = lines_bytes
        table["vits/lines.json"] = lines_bytes
        table["vits/meta.json"] = meta_bytes
        table["vits/text2dur.ms"] = b"\x00" * 64
        table["vits/mel2wav.ms"] = b"\x00" * 64
        built = V.v3_baseline_manifest()
        built["contents"]["voice"] = {"dir": "vits", "sampleRate": 22050}
        built["contents"]["lines"] = "vits/lines.json"
        built["language"] = "ja"
        V.make_v3_card(out, manifest_obj=built, files=table)
        completed = run_cli("validate", out)
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        self.assertIn("E8101", completed.stdout)
        self.assertIn("voice=ja persona=zh lines=zh", completed.stdout)
        self.assertIn("语言：voice=ja persona=zh lines=zh consistent=False", completed.stdout)


if __name__ == "__main__":
    unittest.main()
