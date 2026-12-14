# -*- coding: utf-8 -*-
"""角色语言判定（CardStudio v2.2；主程序 G2P 双轨路由的共用口径）。

打包器与主程序**必须**使用同一套判定。本模块只依赖标准库、不做任何 I/O，
所有函数对 ``None`` / 类型不对 / 空值都返回 ``other``（或 ``None``），绝不抛异常。

语音语言（``vits/meta.json`` 的 ``symbols``，权威）
====================================================

* ``symbols`` 不是 list 或为空 → 直接 ``other``（不回落 ``g2p_type``；调用方给 W8102）。
* **拼音音素集 → ``zh``**：symbol 形如「拼音字母（可含 ``ü``）+ 声调数字 1–5」，
  例如 ``a1`` / ``ma1`` / ``de5`` / ``nü3`` / ``v2``（正则 ``^[A-Za-züÜ]+[1-5]$``）。
  命中数达到阈值才判 ``zh``：

  - 含声调的 symbol 数 **≥ 3**（``TONE_COUNT_MIN``）；或
  - 含声调的 symbol 数 ≥ 1，且占「含字母 symbol（非标点/空白）」的比例 **≥ 0.15**
    （``TONE_RATIO_MIN``）。

* **日文 Open JTalk 音素集 → ``ja``**：symbols 里出现下列任一特征：

  - HK416 / Open JTalk 特有音素字符：``ʃ ʧ ʦ ɯ ɹ ə ɥ ⁼ ʰ``；
  - Open JTalk 记号：``cl`` / ``pau`` / ``sil`` / ``N`` / ``Q`` / 大写 ``A E I O U``；
  - 平假名 / 片假名（含半角片假名）字符。

  判定顺序是**先 zh 后 ja**：一张表里同时出现声调音素与日文记号时以声调为准
  （中文 VITS 的声调符号是最强特征，不能把 zh 判成 ja）。
* 上面都判不出来时，才看 ``g2p_type`` 兜底（次级依据）：

  - ``g2p_type`` 以 ``zh`` 开头或含 ``pinyin`` → ``zh``；
  - ``g2p_type`` 以 ``ja`` 开头或含 ``kana`` / ``jtalk`` / ``open jtalk`` → ``ja``；
  - 其它 → ``other``。

  ``symbols`` 与 ``g2p_type`` 冲突时**以 symbols 为准**；``symbols`` 缺失 / 不是 list /
  为空时不走 ``g2p_type`` 兜底，直接 ``other``。

文本语言（``persona.txt`` / ``lines.json`` 的 ``text`` 字段）
==============================================================

只统计假名（平假名 / 片假名 / 半角片假名）与汉字（CJK 统一表意文字）字符：

* ``kana / (kana + kanji) >= 0.15`` → ``ja``（``KANA_JA_MIN``）；
* ``kana / (kana + kanji) < 0.02`` 且汉字数 ``>= 5`` → ``zh``
  （``KANA_ZH_MAX`` / ``ZH_KANJI_MIN``）；
* 其它（空、纯英文、数字、标点、汉字太少等）→ ``other``。

使用 ``lines.json`` 时只取每条 ``lines[].text`` 拼接（不取 ``zh`` / ``ids`` 等字段）。

``analyze_card`` 与 ``consistent``
==================================

返回 ``{"voice", "persona", "lines", "consistent", "declared"}``：

* ``voice``：由 ``meta`` 推出；``meta is None`` 表示这张卡**没有 voice**（纯 3D 卡），
  ``voice=None``；``meta`` 是 dict（即使读不到 symbols）时返回 ``ja|zh|other``。
* ``persona`` / ``lines``：文本语言 ``ja|zh|other``。
* ``declared``：显式声明的语言（``manifest.language`` / ``--language``），只接受
  ``ja|zh|other``；未填或非法时为 ``None``（非法值由校验规则 E8104 单独报）。
* ``consistent``：**无 voice（voice=None）时不判语言，恒为 True**；有 voice 时，
  把 voice / persona / lines 里的 ``None`` 与 ``other`` 排除后，剩下的值全部相同
  才是 True（例如 voice=ja + persona=zh → False；voice=ja + persona=other + lines=other
  → True；voice=other + persona=zh + lines=zh → True）。
* ``consistent`` 只看 voice / persona / lines，**不含 declared**；显式声明与语音的
  冲突由 E8103 单独校验。

判定口径写在本 docstring；``_evidence/lang-v2.2/README.md`` 有同一份口径的说明与
回归证据（CardStudio v2.2）。
"""

import re

__all__ = [
    "LANGUAGE_VALUES",
    "TONE_COUNT_MIN",
    "TONE_RATIO_MIN",
    "KANA_JA_MIN",
    "KANA_ZH_MAX",
    "ZH_KANJI_MIN",
    "detect_voice_language",
    "detect_text_language",
    "analyze_card",
    "is_language_value",
    "report_language",
]

#: 语言取值（写入 manifest.language / report.json.language）
LANGUAGE_VALUES = ("ja", "zh", "other")

#: 拼音声调 symbol 的形态：拼音字母（含 ü）+ 1–5 声调数字，如 a1 / ma1 / de5 / nü3 / v2
_TONE_SYMBOL_RE = re.compile(r"^[A-Za-z\u00fc\u00dc]+[1-5]$")

#: zh：含声调 symbol 的数量阈值（>= 3 个直接判 zh）
TONE_COUNT_MIN = 3
#: zh：含声调 symbol 占「含字母 symbol」的比例阈值（>= 0.15 判 zh）
TONE_RATIO_MIN = 0.15

#: ja：HK416 / Open JTalk 音素集里的特有音素字符（出现任一即判 ja）
_JA_UNIQUE_PHONEMES = frozenset("\u0283\u02a7\u02a6\u026f\u0279\u0259\u0265\u207c\u02b0")
#: ja：Open JTalk 特有记号（整 token 匹配）；大写 A/E/I/O/U 与 N/Q 也在 HK416 符号表里
_JA_OPENJTALK_TOKENS = frozenset(("cl", "pau", "sil", "N", "Q", "A", "E", "I", "O", "U"))

#: ja：假名字符数 /（假名 + 汉字）>= 0.15 判 ja
KANA_JA_MIN = 0.15
#: zh：假名字符数 /（假名 + 汉字）< 0.02 且汉字 >= 5 判 zh
KANA_ZH_MAX = 0.02
ZH_KANJI_MIN = 5

#: g2p_type 兜底关键字
_ZH_G2P_PREFIXES = ("zh",)
_ZH_G2P_KEYWORDS = ("pinyin",)
_JA_G2P_PREFIXES = ("ja",)
_JA_G2P_KEYWORDS = ("kana", "jtalk", "open jtalk", "open_jtalk", "open-jtalk")


def is_language_value(value):
    """``value`` 是否是合法的语言声明值（``ja`` / ``zh`` / ``other``）。"""
    return isinstance(value, str) and value in LANGUAGE_VALUES


def _is_kana_char(ch):
    code = ord(ch)
    return (
        0x3040 <= code <= 0x309F  # 平假名
        or 0x30A0 <= code <= 0x30FF  # 片假名（含 ー）
        or 0x31F0 <= code <= 0x31FF  # 片假名音标扩展
        or 0xFF66 <= code <= 0xFF9F  # 半角片假名
    )


def _is_kanji_char(ch):
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF
        or 0x3400 <= code <= 0x4DBF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x2FA1F
    )


def _g2p_language(value):
    """``g2p_type`` 次级依据；判不出来返回 ``other``。"""
    if not isinstance(value, str):
        return "other"
    text = value.strip().lower()
    if not text:
        return "other"
    if any(text.startswith(prefix) for prefix in _ZH_G2P_PREFIXES):
        return "zh"
    if any(keyword in text for keyword in _ZH_G2P_KEYWORDS):
        return "zh"
    if any(text.startswith(prefix) for prefix in _JA_G2P_PREFIXES):
        return "ja"
    if any(keyword in text for keyword in _JA_G2P_KEYWORDS):
        return "ja"
    return "other"


def _language_from_symbols(symbols):
    """从非空 symbols 列表判 ja / zh；认不出返回 ``None``（交给 g2p_type 兜底）。"""
    tokens = [item for item in symbols if isinstance(item, str)]
    if not tokens:
        return None

    letterish = [item for item in tokens if any(ch.isalpha() for ch in item)]
    tone_count = sum(1 for item in tokens if _TONE_SYMBOL_RE.match(item.strip()))
    if tone_count >= TONE_COUNT_MIN or (
        tone_count >= 1
        and letterish
        and float(tone_count) / float(len(letterish)) >= TONE_RATIO_MIN
    ):
        return "zh"

    for item in tokens:
        if item in _JA_OPENJTALK_TOKENS:
            return "ja"
        if any(ch in _JA_UNIQUE_PHONEMES for ch in item):
            return "ja"
        if any(_is_kana_char(ch) for ch in item):
            return "ja"
    return None


def detect_voice_language(meta):
    """从 ``vits/meta.json``（dict）判语音语言：``ja`` / ``zh`` / ``other``。

    ``symbols`` 是权威依据；缺失 / 不是 list / 为空 → ``other``（不回落 ``g2p_type``）。
    ``symbols`` 是非空 list 但认不出来时才用 ``g2p_type`` 兜底；两者冲突以 symbols 为准。
    非 dict / ``None`` → ``other``。
    """
    if not isinstance(meta, dict):
        return "other"
    symbols = meta.get("symbols")
    if not isinstance(symbols, list) or not symbols:
        return "other"
    voice = _language_from_symbols(symbols)
    if voice is not None:
        return voice
    return _g2p_language(meta.get("g2p_type"))


def _count_script(text):
    kana = 0
    kanji = 0
    for ch in text:
        if _is_kana_char(ch):
            kana += 1
        elif _is_kanji_char(ch):
            kanji += 1
    return kana, kanji


def detect_text_language(text):
    """从文本（persona.txt / lines.json 的 text）判语言：``ja`` / ``zh`` / ``other``。

    阈值：假名 /（假名 + 汉字）>= 0.15 → ``ja``；该比例 < 0.02 且汉字 >= 5 → ``zh``；
    其余（空、纯英文、数字、符号、汉字过少）→ ``other``。
    """
    if not isinstance(text, str) or not text.strip():
        return "other"
    kana, kanji = _count_script(text)
    total = kana + kanji
    if total <= 0:
        return "other"
    ratio = float(kana) / float(total)
    if ratio >= KANA_JA_MIN:
        return "ja"
    if ratio < KANA_ZH_MAX and kanji >= ZH_KANJI_MIN:
        return "zh"
    return "other"


def analyze_card(meta, persona_text, lines_text, declared=None):
    """汇总一张卡的语言判定。

    :param meta: ``vits/meta.json`` 解析后的 dict；``None`` 表示没有 voice（纯 3D 卡），
        此时 ``voice=None`` 且 ``consistent=True``（不判语言）。
    :param persona_text: persona.txt 文本（读不到传 ``""`` / ``None``）。
    :param lines_text: lines.json 各条 ``text`` 拼接后的文本。
    :param declared: 显式声明的语言（非 ``ja|zh|other`` 时按 ``None`` 处理）。
    :return: ``{"voice": str|None, "persona": str, "lines": str,
        "consistent": bool, "declared": str|None}``。
    """
    voice = None if meta is None else detect_voice_language(meta)
    persona = detect_text_language(persona_text)
    lines = detect_text_language(lines_text)
    declared_value = declared if is_language_value(declared) else None

    if voice is None:
        consistent = True
    else:
        known = {
            value
            for value in (voice, persona, lines)
            if value in ("ja", "zh")
        }
        consistent = len(known) <= 1

    return {
        "voice": voice,
        "persona": persona,
        "lines": lines,
        "consistent": consistent,
        "declared": declared_value,
    }


def report_language(analysis):
    """把 :func:`analyze_card` 的结果裁成 ``report.json.language`` 的 4 键形状。"""
    source = analysis if isinstance(analysis, dict) else {}
    voice = source.get("voice")
    persona = source.get("persona")
    lines = source.get("lines")
    return {
        "voice": voice if is_language_value(voice) else None,
        "persona": persona if is_language_value(persona) else "other",
        "lines": lines if is_language_value(lines) else "other",
        "consistent": bool(source.get("consistent")),
    }
