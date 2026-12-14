"""语义表情组映射：从自研引擎 ``src/anim/mmd-expression.js`` **移植**而来。

运行时**不依赖 Node / JS 文件**：21 个语义组的别名/子串/面板表已由
``tools/extract_js_tables.py`` 提取进 ``morph_data.py``；分类逻辑（别名整名匹配 →
组 morph 递归继承 → 面板/类型/子串启发式 → 口型元音正则）逐段移植自 JS。

引擎的 21 个语义组到规格 §4 的 9 个语义组的折叠（``collapse_to_spec_groups``）：
  - blink  ← blink + blink.L + blink.R + wink + wink.L + wink.R（引擎 hasBlink 口径）
  - mouth  ← mouth + mouth.a/i/u/e/o/n（引擎 hasMouth 口径）
  - 其余 blush/smile/angry/sad/tear/sweat/shadow 一一对应；surprise 不进规格 9 组
"""

from __future__ import annotations

import re
from typing import Any

from .morph_data import (
    EXPRESSION_DEFS,
    EXPRESSION_GROUPS,
    INVERSE_TOKENS,
    REQUIRED_EXPRESSIONS,
)
from .semantic import confidence_tier, normalize_text
from .semantic_data import MMD_STANDARD_VERSION

__all__ = [
    "EXPRESSION_GROUPS",
    "REQUIRED_EXPRESSIONS",
    "NINE_GROUPS",
    "GROUP_FAMILIES",
    "resolve_expressions",
    "classify_morphs",
    "collapse_to_spec_groups",
    "expression_summary",
]

# ─────────────────────────────── 别名索引 ───────────────────────────────

#: 语义组 → 打分（与 JS 一致：别名 jp 1.0 / romaji 0.9 / en 0.88 / cn 0.86）
ALIAS_INDEX: dict[str, list[dict]] = {}
for _def in EXPRESSION_DEFS:
    def _add(values: list[str], score: float, lang: str, _def=_def) -> None:
        for raw in values or []:
            norm = normalize_text(raw)
            if not norm:
                continue
            bucket = ALIAS_INDEX.setdefault(norm, [])
            bucket.append({"group": _def["id"], "score": score, "lang": lang})

    _add(_def["aliases"].get("jp", []), 1.0, "jp")
    _add(_def["aliases"].get("romaji", []), 0.9, "romaji")
    _add(_def["aliases"].get("en", []), 0.88, "en")
    _add(_def["aliases"].get("cn", []), 0.86, "cn")

_NORMALIZED_INVERSE_TOKENS = tuple(normalize_text(t) for t in INVERSE_TOKENS if normalize_text(t))
_VOWEL_JP_RE = re.compile(r"^([あいうえおん])(?:[0-9０-９]*)$")
_VOWEL_EN_RE = re.compile(r"^([aiueon])(?:[0-9]*)$")
_VOWEL_TABLE = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o", "ん": "n",
    "a": "a", "i": "i", "u": "u", "e": "e", "o": "o", "n": "n",
}
_TYPE_BY_ID = {
    0: "group", 1: "vertex", 2: "bone", 3: "uv", 4: "uv1", 5: "uv2",
    6: "uv3", 7: "uv4", 8: "material", 9: "flip", 10: "impulse",
}
_PANEL_BY_ID = {0: "hidden", 1: "eyebrow", 2: "eye", 3: "mouth", 4: "other"}

#: 规格 §4 的 9 个语义组（顺序固定）
NINE_GROUPS = ("blink", "mouth", "blush", "smile", "angry", "sad", "tear", "sweat", "shadow")
#: 规格 9 组 ← 引擎 21 组的折叠关系（顺序即同分时的稳定顺序）
GROUP_FAMILIES = {
    "blink": ("blink", "blink.L", "blink.R", "wink", "wink.L", "wink.R"),
    "mouth": ("mouth", "mouth.a", "mouth.i", "mouth.u", "mouth.e", "mouth.o", "mouth.n"),
    "blush": ("blush",),
    "smile": ("smile",),
    "angry": ("angry",),
    "sad": ("sad",),
    "tear": ("tear",),
    "sweat": ("sweat",),
    "shadow": ("shadow",),
}


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _get(container: Any, key: str, default: Any = None) -> Any:
    if isinstance(container, dict):
        return container.get(key, default)
    return getattr(container, key, default)


def _morph_type(morph: Any) -> str:
    t = _attr(morph, "type_name", None)
    if isinstance(t, str):
        return t
    t = _attr(morph, "typeName", None)
    if isinstance(t, str):
        return t
    num = _attr(morph, "type", None)
    if isinstance(num, int):
        return _TYPE_BY_ID.get(num, "")
    return ""


def _morph_panel(morph: Any) -> str:
    p = _attr(morph, "panel_name", None)
    if isinstance(p, str):
        return p
    p = _attr(morph, "panelName", None)
    if isinstance(p, str):
        return p
    num = _attr(morph, "panel", None)
    if isinstance(num, int):
        return _PANEL_BY_ID.get(num, "other")
    return ""


def _has_inverse_token(norm: str) -> bool:
    return any(tok and tok in norm for tok in _NORMALIZED_INVERSE_TOKENS)


def _match_alias(norm_name: str) -> dict | None:
    if not norm_name:
        return None
    bucket = ALIAS_INDEX.get(norm_name)
    if not bucket:
        return None
    best = None
    for hit in bucket:
        if best is None or hit["score"] > best["score"]:
            best = hit
    return best


class _State:
    __slots__ = ("cache", "visiting", "morphs")

    def __init__(self, morphs: list[Any]):
        self.cache: list[Any] = [None] * len(morphs)
        self.visiting: list[bool] = [False] * len(morphs)
        self.morphs = morphs


def _classify_morph(model: Any, index: int, state: _State) -> dict:
    cached = state.cache[index]
    if cached is not None:
        return cached
    morph = state.morphs[index] if 0 <= index < len(state.morphs) else None
    if morph is None:
        empty = {"groups": [], "primary": None, "unclassified": True}
        state.cache[index] = empty
        return empty
    if state.visiting[index]:
        # 组 morph 自引用/环：返回空，不让递归爆栈（不写 cache）
        return {"groups": [], "primary": None, "unclassified": True, "cycle": True}
    state.visiting[index] = True

    mtype = _morph_type(morph)
    panel = _morph_panel(morph)
    name = _attr(morph, "name", "")
    name = name if isinstance(name, str) else ""
    name_en = _attr(morph, "name_en", None)
    if name_en is None:
        name_en = _attr(morph, "nameEn", "")
    name_en = name_en if isinstance(name_en, str) else ""
    norm = normalize_text(name)
    norm_en = normalize_text(name_en)
    inverse = _has_inverse_token(norm) or _has_inverse_token(norm_en)
    groups: list[dict] = []

    def push(group: str, score: float, via: str) -> None:
        if not any(g["group"] == group for g in groups):
            groups.append({"group": group, "score": score, "via": via, "inverse": inverse})

    # 1) 名字别名（先本地名，再通用名）
    alias = _match_alias(norm) or _match_alias(norm_en)
    if alias:
        push(alias["group"], alias["score"], "en-alias" if alias["lang"] == "en" else "alias")

    # 2) 组 morph：递归子项（子项语义一致时继承）
    data = _attr(morph, "data", None)
    if mtype == "group" and data is not None:
        child_indices = _get(data, "indices", None)
        weights = _get(data, "weights", None)
        if child_indices is not None:
            child_groups: dict[str, dict] = {}
            for k in range(len(child_indices)):
                child = child_indices[k]
                weight = weights[k] if weights is not None and k < len(weights) else 1
                try:
                    if not isinstance(weight, (int, float)) or weight != weight or weight in (float("inf"), float("-inf")):
                        continue
                except TypeError:
                    continue
                if weight <= 0:
                    continue
                sub = _classify_morph(model, int(child), state)
                for g in sub["groups"]:
                    prev = child_groups.get(g["group"])
                    if prev is None or g["score"] > prev["score"]:
                        child_groups[g["group"]] = {**g, "score": g["score"] * 0.95}
            for group, hit in child_groups.items():
                push(group, hit["score"], "group-child")

    # 3) 启发式（面板 + 类型 + token）
    tokens = (norm, norm_en)

    def has_token(token_list: list[str] | tuple[str, ...]) -> bool:
        normed = [normalize_text(tok) for tok in token_list]
        return any(
            t and any(tok and tok in t for tok in normed)
            for t in tokens
        )

    if not alias:
        if mtype == "material":
            if has_token(["照", "頬", "赤", "cheek", "blush", "脸红", "红晕"]):
                push("blush", 0.82, "material-heuristic")
            if has_token(["影", "shadow", "black", "黒", "黑化", "dark", "暗"]):
                push("shadow", 0.80, "material-heuristic")
            if has_token(["透過", "透明", "透明化", "alpha"]):
                push("shadow", 0.60, "material-heuristic")
        elif panel == "eye":
            if has_token(["閉", "close", "blink", "瞬", "まばたき"]):
                push("blink", 0.85, "eye-heuristic")
            elif has_token(["ウィンク", "wink"]):
                push("wink", 0.85, "eye-heuristic")
            elif has_token(["怒", "睨", "じと", "ジト", "キリ", "ｷﾘ"]):
                push("angry", 0.70, "eye-heuristic")
            elif has_token(["悲", "泣", "困"]):
                push("sad", 0.70, "eye-heuristic")
            elif has_token(["びっくり", "驚"]):
                push("surprise", 0.70, "eye-heuristic")
            elif has_token(["笑", "にこ", "にや"]):
                push("smile", 0.68, "eye-heuristic")
            elif has_token(["涙", "泪"]):
                push("tear", 0.68, "eye-heuristic")
            elif has_token(["目", "eye", "瞳"]):
                # 纯「眼睛」类 morph（じと目/星目/…）：归 eyeOther，不做语义驱动
                push("eyeOther", 0.40, "eye-heuristic")
        elif panel == "mouth":
            if has_token(["口角下", "への字"]):
                push("sad", 0.62, "mouth-heuristic")
            elif has_token(["口角上", "にや", "にこ", "笑"]):
                push("smile", 0.62, "mouth-heuristic")
            if not groups and has_token(["口", "mouth"]):
                push("mouth", 0.60, "mouth-heuristic")
        elif panel in ("other", "eyebrow"):
            if has_token(["照", "頬", "赤面", "blush", "cheek"]):
                push("blush", 0.80, "other-heuristic")
            elif has_token(["涙", "泪", "tear"]):
                push("tear", 0.80, "other-heuristic")
            elif has_token(["汗", "sweat"]):
                push("sweat", 0.80, "other-heuristic")
            elif has_token(["影", "shadow", "黒化"]):
                push("shadow", 0.78, "other-heuristic")
            elif has_token(["がーん", "しょぼ", "悲", "泣"]):
                push("sad", 0.80, "other-heuristic")

    # 4) 口型元音：面板 mouth + 名字 = 元音(+数字)
    if panel == "mouth":
        vowel = _VOWEL_JP_RE.match(norm) or _VOWEL_EN_RE.match(norm_en)
        if vowel:
            push(f"mouth.{_VOWEL_TABLE[vowel.group(1)]}", 0.95, "vowel")

    groups.sort(key=lambda g: g["score"], reverse=True)
    primary = groups[0]["group"] if groups else None
    result = {"groups": groups, "primary": primary, "unclassified": len(groups) == 0}
    state.cache[index] = result
    state.visiting[index] = False
    return result


def resolve_expressions(model: Any, include_eye_other: bool = False) -> dict:
    """解析模型全部 morph → 语义组（mmd-expression.js resolveExpressions 的移植）。"""
    morphs = _attr(model, "morphs", None)
    if morphs is None:
        morphs = []
    morphs = list(morphs)
    state = _State(morphs)

    semantic: dict[str, list[int]] = {gid: [] for gid in EXPRESSION_GROUPS}
    detail: dict[str, list[dict]] = {gid: [] for gid in EXPRESSION_GROUPS}
    # 「眼睛杂项」不是驱动语义，但保留桶供 include_eye_other / 调试
    semantic["eyeOther"] = []
    detail["eyeOther"] = []
    per_morph: list[dict] = []
    classified = 0
    by_type: dict[str, int] = {}

    for i, morph in enumerate(morphs):
        result = _classify_morph(model, i, state)
        groups = result["groups"]
        if not include_eye_other:
            groups = [g for g in groups if g["group"] != "eyeOther"]
        if groups:
            classified += 1
        mtype = _morph_type(morph)
        panel = _morph_panel(morph)
        name = _attr(morph, "name", "")
        name_en = _attr(morph, "name_en", None)
        if name_en is None:
            name_en = _attr(morph, "nameEn", "")
        per_morph.append(
            {
                "index": i,
                "name": name if isinstance(name, str) else "",
                "name_en": name_en if isinstance(name_en, str) else "",
                "type": mtype,
                "panel": panel,
                "groups": groups,
            }
        )
        type_label = mtype or "unknown"
        by_type[type_label] = by_type.get(type_label, 0) + 1
        for hit in groups:
            if hit["group"] == "eyeOther" and not include_eye_other:
                continue
            bucket = semantic.get(hit["group"])
            if bucket is None:
                continue
            bucket.append(i)
            detail[hit["group"]].append(
                {
                    "index": i,
                    "name": name if isinstance(name, str) else "",
                    "name_en": name_en if isinstance(name_en, str) else "",
                    "type": type_label,
                    "panel": panel,
                    "score": hit["score"],
                    "via": hit["via"],
                    "inverse": bool(hit.get("inverse")),
                    "tier": confidence_tier(hit["score"]),
                }
            )

    # 同一组内按分数降序（主 morph 在最前）
    for gid in EXPRESSION_GROUPS:
        detail[gid] = [
            e for _, e in sorted(
                enumerate(detail[gid]), key=lambda pair: -pair[1]["score"]
            )
        ]
        semantic[gid] = [e["index"] for e in detail[gid]]

    unresolved = [gid for gid in EXPRESSION_GROUPS if not semantic[gid]]
    stats = {
        "version": MMD_STANDARD_VERSION,
        "morphs": len(morphs),
        "classified": classified,
        "unclassified": len(morphs) - classified,
        "by_type": by_type,
        "groups_found": [gid for gid in EXPRESSION_GROUPS if semantic[gid]],
        "groups_missing": list(unresolved),
        "counts": {gid: len(semantic[gid]) for gid in EXPRESSION_GROUPS},
        "has_blink": bool(semantic["blink"] or semantic["wink"]),
        "has_mouth": bool(semantic["mouth"] or semantic["mouth.a"]),
        "has_blush": bool(semantic["blush"]),
    }
    return {
        "version": MMD_STANDARD_VERSION,
        "semantic": semantic,
        "detail": detail,
        "unresolved": unresolved,
        "per_morph": per_morph,
        "stats": stats,
    }


def classify_morphs(model: Any) -> dict:
    """别名：resolve_expressions（分类单个模型的全部 morph）。"""
    return resolve_expressions(model)


def collapse_to_spec_groups(expr_result: dict) -> dict:
    """把引擎 21 组折叠成规格 §4 的 9 组（groups/types/confidence/unresolved）。"""
    detail = expr_result["detail"]
    groups: dict[str, list[int]] = {}
    confidence: dict[str, str] = {}
    types: dict[str, str] = {}
    unresolved: list[str] = []
    for group in NINE_GROUPS:
        entries: list[dict] = []
        for sub in GROUP_FAMILIES[group]:
            entries.extend(detail.get(sub, []))
        # 稳定排序：分数降序；同分保持子组顺序 + 组内原顺序
        entries = sorted(entries, key=lambda e: -e["score"])
        seen: set[int] = set()
        indices: list[int] = []
        for entry in entries:
            idx = entry["index"]
            if idx in seen:
                continue
            seen.add(idx)
            indices.append(idx)
            types[str(idx)] = entry["type"]
        groups[group] = indices
        if entries:
            confidence[group] = entries[0].get("tier") or confidence_tier(entries[0]["score"])
        else:
            unresolved.append(group)
    return {
        "version": 1,
        "groups": groups,
        "types": types,
        "confidence": confidence,
        "unresolved": unresolved,
    }


def expression_summary(model: Any) -> dict:
    """表情摘要（引擎 getExpressionSummary 口径，21 组；调试/报告用）。"""
    all_res = resolve_expressions(model)
    groups = {}
    for gid in EXPRESSION_GROUPS:
        first = all_res["detail"][gid][0] if all_res["detail"][gid] else None
        groups[gid] = (
            {
                "index": first["index"],
                "name": first["name"],
                "type": first["type"],
                "score": first["score"],
                "tier": first["tier"],
                "inverse": first["inverse"],
                "count": len(all_res["detail"][gid]),
            }
            if first
            else None
        )
    return {
        "version": all_res["version"],
        "morphs": all_res["stats"]["morphs"],
        "groups": groups,
        "missing": list(all_res["unresolved"]),
        "has_blink": all_res["stats"]["has_blink"],
        "has_mouth": all_res["stats"]["has_mouth"],
        "has_blush": all_res["stats"]["has_blush"],
    }
