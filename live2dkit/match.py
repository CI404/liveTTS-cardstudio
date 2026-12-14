# -*- coding: utf-8 -*-
"""live2dkit.match —— 角色卡 ↔ 用户 Live2D 模型库的匹配（PACKER_HANDOFF §12.4）。

四级证据（权重从高到低，分数累加、上限 100）：
    1. explicit    模型目录 forCard.txt == 卡 id，或模型目录名/modelId == 卡 id   +85
    2. name        卡 names/id/name ↔ 模型 modelId/name/entry stem/目录名        exact +50 / prefix +40 / contains +30
    3. motionGroups 卡的 motionGroups 与模型动作组 Jaccard ≥ 0.6              +15 + 15·ratio
    4. paramSig    §12.4「指纹」：
         - paramSig 相等：cdi3 +85 / xklive 或 unknown +55 / model3 与 none 不参与
         - 参数 Jaccard ≥ 0.8 且贴图数相同：cdi3 +60 / xklive 或 unknown +30

只把 score ≥ 20 的候选放进 ``matches``；按 score 降序返回**全部**候选，不猜。
置信度：score ≥ 70 → high；40–69 → medium；< 40 → low；
多候选且最高分 < 60 时全部压成 low（§12.4）。

所有阈值/权重都定义在本文件顶部，README 有逐条理由。
"""

from __future__ import annotations

import re
import unicodedata

from .scan import GENERIC_DIR_NAMES, canonical_params, compute_param_sig, entry_stem

__all__ = ["match", "normalize_name", "MATCH_THRESHOLD"]

# --------------------------------------------------------------------------- #
# 阈值与权重（改动请同步 README「阈值」一节）
# --------------------------------------------------------------------------- #
#: 进入 matches 列表的最低分。
MATCH_THRESHOLD = 20

#: 置信度分档。
CONFIDENCE_HIGH_MIN = 70
CONFIDENCE_MEDIUM_MIN = 40

#: 多候选且最高分低于此值时，所有候选的 confidence 一律压成 low。
AMBIGUOUS_TOP_THRESHOLD = 60

#: 1) 显式
SCORE_EXPLICIT = 85

#: 2) 名字
SCORE_NAME_EXACT = 50
SCORE_NAME_PREFIX = 40
SCORE_NAME_CONTAINS = 30
#: 包含/前缀匹配要求短串至少这么长（纯 ASCII 3；含 CJK 等宽字符 2），避免 "a" 命中一切。
MIN_CONTAINMENT_LEN_ASCII = 3
MIN_CONTAINMENT_LEN_CJK = 2

#: 3) 动作组：Jaccard = |交集| / |并集|，≥ 0.6 才算命中。
MOTION_MIN_RATIO = 0.6
SCORE_MOTION_BASE = 15
SCORE_MOTION_SPAN = 15

#: 4) 指纹
#:   参数来源 → 证据强度。model3（从 Groups/motions 反推）不可跨模型比较，权重 0 表示不采信。
SIG_EQUAL_SCORE = {"cdi3": 85, "xklive": 55, "unknown": 55, "model3": 0, "none": 0}
PARAM_JACCARD_MIN = 0.8
PARAM_JACCARD_SCORE = {"cdi3": 60, "xklive": 30, "unknown": 30, "model3": 0, "none": 0}

_WS_RE = re.compile(r"\s+")
_NAME_SEP_RE = re.compile(r"[\s_\-.]+")


# --------------------------------------------------------------------------- #
# 归一化
# --------------------------------------------------------------------------- #
def _norm_id(value):
    """显式比较用：NFKC + 去所有空白 + casefold。"""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value)
    return _WS_RE.sub("", text).casefold()


def normalize_name(value):
    """名字比较用：NFKC + casefold + 去掉分隔符（空白 / ``_`` / ``-`` / ``.``）。"""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    return _NAME_SEP_RE.sub("", text)


def _norm_group(value):
    if not isinstance(value, str):
        return ""
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _norm_sig(value):
    if not isinstance(value, str):
        return ""
    return value.strip().casefold()


def _min_containment_len(text):
    """短串最小长度：含 CJK/假名等宽字符按 2，纯 ASCII/拉丁按 3。"""
    for ch in text:
        if ord(ch) >= 0x2E80:
            return MIN_CONTAINMENT_LEN_CJK
    return MIN_CONTAINMENT_LEN_ASCII


# --------------------------------------------------------------------------- #
# 卡片侧解析
# --------------------------------------------------------------------------- #
def _card_names(card_id, manifest, hint):
    raw = [card_id]
    manifest_id = manifest.get("id")
    if isinstance(manifest_id, str):
        raw.append(manifest_id)
    manifest_name = manifest.get("name")
    if isinstance(manifest_name, str):
        raw.append(manifest_name)
    hint_names = hint.get("names")
    if isinstance(hint_names, list):
        raw.extend(hint_names)
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        normalized = normalize_name(item)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        out.append(normalized)
    return out


def _card_groups(hint):
    raw = hint.get("motionGroups")
    out = set()
    if isinstance(raw, list):
        for item in raw:
            key = _norm_group(item)
            if key:
                out.add(key)
    return out


def _card_texture_count(hint):
    value = hint.get("textureCount")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    return None


# --------------------------------------------------------------------------- #
# 模型侧解析
# --------------------------------------------------------------------------- #
def _model_names(entry):
    raw = [entry.get("modelId"), entry.get("name")]
    entry_name = entry.get("entry")
    if isinstance(entry_name, str) and entry_name.strip():
        raw.append(entry_stem(entry_name))
    dir_value = entry.get("dir")
    if isinstance(dir_value, str):
        for part in dir_value.replace("\\", "/").split("/"):
            if part and part != "." and part.casefold() not in GENERIC_DIR_NAMES:
                raw.append(part)
    extra = entry.get("names")
    if isinstance(extra, list):
        raw.extend(extra)
    out = []
    seen = set()
    generic = {normalize_name(name) for name in GENERIC_DIR_NAMES}
    for item in raw:
        if not isinstance(item, str):
            continue
        normalized = normalize_name(item)
        if not normalized or normalized in seen or normalized in generic:
            continue
        seen.add(normalized)
        out.append(normalized)
    return out


def _model_groups(entry):
    raw = entry.get("motionGroups")
    out = set()
    if isinstance(raw, list):
        for item in raw:
            key = _norm_group(item)
            if key:
                out.add(key)
    return out


def _model_textures(entry):
    value = entry.get("textures")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    return None


def _model_id(entry):
    model_id = entry.get("modelId")
    if isinstance(model_id, str) and model_id.strip():
        return model_id.strip()
    dir_value = entry.get("dir")
    if isinstance(dir_value, str) and dir_value.strip():
        parts = [p for p in dir_value.replace("\\", "/").split("/") if p and p != "."]
        if parts:
            return parts[-1]
    return ""


# --------------------------------------------------------------------------- #
# 四级证据
# --------------------------------------------------------------------------- #
def _explicit_hit(entry, card_id_norm):
    """§12.4-1：forCard.txt 内容 == 卡 id；或模型目录名 == 卡 id。"""
    if not card_id_norm:
        return False
    forcard = entry.get("forCard")
    if isinstance(forcard, str) and _norm_id(forcard) == card_id_norm:
        return True
    model_id = entry.get("modelId")
    if isinstance(model_id, str) and _norm_id(model_id) == card_id_norm:
        return True
    dir_value = entry.get("dir")
    if isinstance(dir_value, str):
        parts = [p for p in dir_value.replace("\\", "/").split("/") if p and p != "."]
        # 顶层目录名（标准库布局 = modelId）与模型根目录名各查一次
        for part in parts[-1:] + parts[:1]:
            if _norm_id(part) == card_id_norm:
                return True
    return False


def _name_hit(card_names, model_names):
    """§12.4-2：exact > prefix > contains；返回 (level, score) 或 (None, 0)。"""
    if not card_names or not model_names:
        return None, 0
    best = None
    for card_name in card_names:
        for model_name in model_names:
            if card_name == model_name:
                return "exact", SCORE_NAME_EXACT
            shorter, longer = (
                (card_name, model_name) if len(card_name) <= len(model_name) else (model_name, card_name)
            )
            if len(shorter) < _min_containment_len(shorter):
                continue
            if longer.startswith(shorter):
                level, score = "prefix", SCORE_NAME_PREFIX
            elif shorter in longer:
                level, score = "contains", SCORE_NAME_CONTAINS
            else:
                continue
            if best is None or score > best[1]:
                best = (level, score)
    if best is None:
        return None, 0
    return best


def _motion_ratio(card_groups, model_groups):
    """§12.4-3：动作组 Jaccard。未命中返回 None。"""
    if not card_groups or not model_groups:
        return None
    inter = len(card_groups & model_groups)
    if inter == 0:
        return None
    union = len(card_groups | model_groups)
    ratio = inter / union
    if ratio + 1e-9 < MOTION_MIN_RATIO:
        return None
    return ratio


def _fingerprint_hit(card_sig, card_params, card_textures, entry):
    """§12.4-4：指纹。返回 (加分, basis 追加项)。"""
    tokens = []
    scores = []

    source = entry.get("paramSource")
    source = source.strip().casefold() if isinstance(source, str) else "unknown"
    if source not in SIG_EQUAL_SCORE:
        source = "unknown"

    model_params = canonical_params(entry.get("params"))
    model_sig = _norm_sig(entry.get("paramSig"))
    if not model_sig and model_params:
        model_sig = _norm_sig(compute_param_sig(model_params))

    # a) paramSig 相等（§12.4「最高置信」；但只对可信来源采信）
    if card_sig and model_sig and card_sig == model_sig:
        weight = SIG_EQUAL_SCORE[source]
        if weight > 0:
            scores.append(weight)
            tokens.append("paramSig")

    # b) 参数集合 Jaccard ≥ 0.8 且贴图数相同
    if card_params and model_params:
        card_set = set(card_params)
        model_set = set(model_params)
        union = card_set | model_set
        if union:
            jaccard = len(card_set & model_set) / len(union)
            textures_same = (
                card_textures is not None
                and card_textures > 0
                and _model_textures(entry) == card_textures
            )
            if jaccard + 1e-9 >= PARAM_JACCARD_MIN and textures_same:
                weight = PARAM_JACCARD_SCORE[source]
                if weight > 0:
                    scores.append(weight)
                    tokens.append("paramJaccard")

    return (max(scores) if scores else 0), tokens


def _confidence(score):
    if score >= CONFIDENCE_HIGH_MIN:
        return "high"
    if score >= CONFIDENCE_MEDIUM_MIN:
        return "medium"
    return "low"


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #
def _iter_models(models_index):
    if isinstance(models_index, dict):
        models = models_index.get("models")
        return models if isinstance(models, list) else []
    if isinstance(models_index, list):
        return models_index
    return []


def match(card_id, card_manifest=None, models_index=None):
    """按 §12.4 匹配：``match(card_id, card_manifest, models_index)``。

    - ``card_id``：卡 id（manifest["id"]）。
    - ``card_manifest``：已解析的 manifest dict（含 ``id`` / ``name`` / ``contents.live2dHint``）。
    - ``models_index``：``scan_library()`` 的结果（或直接传 models 列表）。
    - 返回 ``{"matches": [{"modelId", "score", "basis", "confidence"}, ...]}``，
      按 score 降序，含全部 score ≥ 20 的候选；``basis`` 取值见模块 docstring。

    兼容旧的两参调用 ``match(card_manifest, models_index)``（此时卡 id 取 manifest["id"]）。
    """
    # 两参兼容：match(manifest, index)
    if models_index is None and isinstance(card_id, dict):
        models_index = card_manifest
        card_manifest = card_id
        card_id = None

    manifest = card_manifest if isinstance(card_manifest, dict) else {}

    card_id_text = card_id if isinstance(card_id, str) else ""
    if not card_id_text.strip():
        manifest_id = manifest.get("id")
        card_id_text = manifest_id if isinstance(manifest_id, str) else ""
    card_id_text = card_id_text.strip()
    card_id_norm = _norm_id(card_id_text)

    contents = manifest.get("contents")
    hint = {}
    if isinstance(contents, dict) and isinstance(contents.get("live2dHint"), dict):
        hint = contents["live2dHint"]

    card_names = _card_names(card_id_text, manifest, hint)
    card_groups = _card_groups(hint)
    card_sig = _norm_sig(hint.get("paramSig"))
    card_params = canonical_params(hint.get("params"))
    card_textures = _card_texture_count(hint)

    by_id = {}
    for entry in _iter_models(models_index):
        if not isinstance(entry, dict):
            continue
        model_id = _model_id(entry)
        if not model_id:
            continue

        score = 0
        basis = []

        if _explicit_hit(entry, card_id_norm):
            score += SCORE_EXPLICIT
            basis.append("explicit")

        _level, name_score = _name_hit(card_names, _model_names(entry))
        if name_score:
            score += name_score
            basis.append("name")

        ratio = _motion_ratio(card_groups, _model_groups(entry))
        if ratio is not None:
            score += int(round(SCORE_MOTION_BASE + SCORE_MOTION_SPAN * ratio))
            basis.append("motionGroups")

        fp_score, fp_tokens = _fingerprint_hit(card_sig, card_params, card_textures, entry)
        if fp_score:
            score += fp_score
            basis.extend(fp_tokens)

        score = min(100, int(score))
        if score < MATCH_THRESHOLD:
            continue

        candidate = {
            "modelId": model_id,
            "score": score,
            "basis": basis,
            "confidence": _confidence(score),
        }
        previous = by_id.get(model_id)
        if previous is None or score > previous["score"]:
            by_id[model_id] = candidate

    matches = sorted(
        by_id.values(),
        key=lambda item: (-item["score"], item["modelId"].casefold(), item["modelId"]),
    )

    # §12.4：多个候选且最高分 < 60 → 全部不能给 high（这里统一压成 low，交给用户选）
    if len(matches) > 1 and matches[0]["score"] < AMBIGUOUS_TOP_THRESHOLD:
        for item in matches:
            item["confidence"] = "low"

    return {"matches": matches}
