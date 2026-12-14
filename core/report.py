# -*- coding: utf-8 -*-
"""卡 v3 的 ``report.json`` 构造与 ``pmxkit`` 可选依赖桥。

契约：PACKER_HANDOFF §7（report.json 形状）/ §11（贴图预算）/ §12.2；
包间接口：PACKER_ALIGN_v3 §3（``pmxkit.analyze(pmx_path)`` 的返回键）。

``pmxkit`` 是另一个工作包，**不 hard depend**：没导入到时返回最小 report
（source/sizeBytes + errors 里注明 pmxkit 不可用），打包照常完成。
"""

import json

from . import constants
from . import language as language_mod

__all__ = [
    "analyze_pmx",
    "build_report",
    "minimal_report",
    "bake_payloads",
    "dump_json",
    "coverage_from_analysis",
]


# ---------------------------------------------------------------------------
# pmxkit 桥（try/except ImportError 兜底）
# ---------------------------------------------------------------------------


def _load_pmxkit():
    """尝试导入 ``pmxkit``；没合入/导入失败返回 ``None``（测试可 patch 本函数）。"""
    try:
        import pmxkit  # type: ignore[import-not-found]
    except ImportError:
        return None
    except Exception:  # noqa: BLE001 - 可选依赖的任何导入失败都按「不可用」处理
        return None
    return pmxkit


def analyze_pmx(pmx_path):
    """调用 ``pmxkit.analyze(pmx_path)``；返回 ``(analysis | None, error_text)``。

    * 没有 pmxkit / 接口缺失 / 解析抛异常（如 ``PmxError``）都退化成 ``analysis=None``；
    * 失败原因写进返回的 ``error_text``，由调用方放进 ``report.json.errors``。
    """
    pmxkit = _load_pmxkit()
    if pmxkit is None:
        return None, "pmxkit 不可用（未安装或未合入），report.json 只写最小信息"
    analyze = getattr(pmxkit, "analyze", None)
    if not callable(analyze):
        return None, "pmxkit 缺少 analyze() 接口"
    try:
        analysis = analyze(str(pmx_path))
    except Exception as exc:  # noqa: BLE001 - pmxkit.PmxError 等一律降级为 report.errors
        return None, "pmxkit.analyze 失败：%s" % exc
    if not isinstance(analysis, dict):
        return None, "pmxkit.analyze 返回的不是 JSON 对象"
    return analysis, ""


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def dump_json(obj):
    """按 UTF-8 无 BOM、缩进 2、中文不转义序列化。"""
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")


def _as_int(value, default=0):
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return default


def _string_list(value):
    if not isinstance(value, list):
        return []
    return [item if isinstance(item, str) else str(item) for item in value]


def _unique_strings(*lists):
    seen = set()
    result = []
    for items in lists:
        for item in items or []:
            text = item if isinstance(item, str) else str(item)
            if text in seen:
                continue
            seen.add(text)
            result.append(text)
    return result


def _counts_block(value):
    source = value if isinstance(value, dict) else {}
    return {
        key: _as_int(source.get(key)) for key in constants.REPORT_COUNT_KEYS
    }


def _textures_block(value):
    source = value if isinstance(value, dict) else {}
    block = {}
    for key in constants.REPORT_TEXTURE_KEYS:
        if key == "missing":
            block[key] = _string_list(source.get(key))
        elif key == "oversize":
            items = source.get(key)
            cleaned = []
            if isinstance(items, list):
                for entry in items:
                    if isinstance(entry, dict):
                        cleaned.append(
                            {
                                "path": str(entry.get("path") or ""),
                                "w": _as_int(entry.get("w")),
                                "h": _as_int(entry.get("h")),
                            }
                        )
                    elif isinstance(entry, str):
                        cleaned.append({"path": entry, "w": 0, "h": 0})
            block[key] = cleaned
        else:
            block[key] = _as_int(source.get(key))
    return block


def coverage_from_analysis(analysis):
    """从 rig / expressions 推 coverage（pmxkit 没给 coverage 时的兜底）。

    * ``keyBones``：自研引擎 ``KEY_SEMANTICS`` 的 6 个关键骨里已解析（下标 >= 0 且不是
      low 置信）的数量，形如 ``"6/6"``；
    * ``blink`` / ``mouth`` / ``blush``：``expressions.groups`` 对应组非空。
    """
    analysis = analysis if isinstance(analysis, dict) else {}
    rig = analysis.get("rig") if isinstance(analysis.get("rig"), dict) else {}
    bones = rig.get("bones") if isinstance(rig.get("bones"), dict) else {}
    confidence = rig.get("confidence") if isinstance(rig.get("confidence"), dict) else {}
    resolved = 0
    for name in constants.KEY_BONE_SEMANTICS:
        index = bones.get(name)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            continue
        if confidence.get(name) == "low":
            continue
        resolved += 1
    expressions = (
        analysis.get("expressions") if isinstance(analysis.get("expressions"), dict) else {}
    )
    groups = expressions.get("groups") if isinstance(expressions.get("groups"), dict) else {}

    def _has(group):
        value = groups.get(group)
        return isinstance(value, list) and len(value) > 0

    given = analysis.get("coverage") if isinstance(analysis.get("coverage"), dict) else {}
    key_bones = given.get("keyBones")
    if not isinstance(key_bones, str) or not key_bones:
        key_bones = "%d/%d" % (resolved, len(constants.KEY_BONE_SEMANTICS))
    blink = given.get("blink") if isinstance(given.get("blink"), bool) else _has("blink")
    mouth = given.get("mouth") if isinstance(given.get("mouth"), bool) else _has("mouth")
    blush = given.get("blush") if isinstance(given.get("blush"), bool) else _has("blush")
    return {
        "keyBones": key_bones,
        "blink": bool(blink),
        "mouth": bool(mouth),
        "blush": bool(blush),
    }


# ---------------------------------------------------------------------------
# report.json
# ---------------------------------------------------------------------------


def build_report(
    analysis, source_pmx="", size_bytes=0, warnings=None, errors=None, language=None
):
    """组装一份满足 §7 形状的 report.json（缺的子字段自动补默认值）。

    顶层附加可选字段 ``sdef``（HANDOFF §9）：``pmxkit.analyze()`` 报 SDEF 权重
    顶点时为 ``true``，否则 ``false``；旧 report.json 没有该字段也合法（按 false 读）。
    CardStudio 2.2：传入 ``language``（:func:`core.language.analyze_card` 的结果）时，
    顶层追加 ``"language": {"voice", "persona", "lines", "consistent"}``（4 键）。
    """
    analysis = analysis if isinstance(analysis, dict) else {}
    source = analysis.get("source") if isinstance(analysis.get("source"), dict) else {}
    size = _as_int(source.get("sizeBytes"), 0) or _as_int(size_bytes, 0)
    payload = {
        "version": constants.REPORT_VERSION,
        "source": {
            "pmx": source_pmx if source_pmx else str(source.get("pmx") or ""),
            "sizeBytes": size,
        },
        "counts": _counts_block(analysis.get("counts")),
        "textures": _textures_block(analysis.get("textures")),
        "coverage": coverage_from_analysis(analysis),
        "sdef": bool(analysis.get(constants.REPORT_SDEF_KEY)),
        "warnings": _unique_strings(_string_list(analysis.get("warnings")), warnings or []),
        "errors": _unique_strings(_string_list(analysis.get("errors")), errors or []),
    }
    if language is not None:
        payload["language"] = language_mod.report_language(language)
    return payload


def minimal_report(source_pmx="", size_bytes=0, warnings=None, errors=None, language=None):
    """最小 report.json（无 pmxkit / 非 PMX 的 v3 卡也满足必需字段）。"""
    return build_report(
        {},
        source_pmx=source_pmx,
        size_bytes=size_bytes,
        warnings=warnings,
        errors=errors,
        language=language,
    )


def bake_payloads(analysis):
    """从 analyze() 结果取出四个烘焙文件（rig/expressions/materials/idle）。

    :return: ``{卡内文件名: bytes}``；只有 analyze() 给了非空 dict 才产出。
    """
    result = {}
    if not isinstance(analysis, dict):
        return result
    for key, _manifest_key, filename in constants.BAKE_FILES:
        value = analysis.get(key)
        if isinstance(value, dict) and value:
            result[filename] = dump_json(value)
    return result
