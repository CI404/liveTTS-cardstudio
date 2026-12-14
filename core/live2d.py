# -*- coding: utf-8 -*-
"""``live2dkit`` 可选依赖桥 + Live2D 匹配 / hint 编排（PACKER_HANDOFF §12）。

* ``live2dkit`` 是另一个工作包（``cardstudio/live2dkit/``），**不 hard depend**：
  ``import`` 放在函数里，没合入时返回明确错误，CLI 映射为退出码 2；
* ``match-live2d``：``scan_library`` → ``match(card_id, manifest, index)`` →
  仅当最高候选 ``high`` / ``medium`` 才自动写 binding（低置信只展示，不猜）；
  写盘走 ``live2dkit.write_bindings``（会与磁盘已有内容合并、保留用户手选）；
* ``pack --hint-from``：``build_hint(<模型目录>)`` → 写进 ``contents.live2dHint``。
"""

import json
import os

from . import constants
from . import container
from . import manifest as manifest_mod

__all__ = [
    "hint_from_live2d",
    "match_live2d",
    "read_card_manifest",
    "_load_live2dkit",
]


def _load_live2dkit():
    """尝试导入 ``live2dkit``；没合入/导入失败返回 ``None``（测试可 patch 本函数）。"""
    try:
        import live2dkit  # type: ignore[import-not-found]
    except ImportError:
        return None
    except Exception:  # noqa: BLE001 - 可选依赖的任何导入失败都按「不可用」处理
        return None
    return live2dkit


# ---------------------------------------------------------------------------
# 读卡的 manifest（.lcard 或目录）
# ---------------------------------------------------------------------------


def read_card_manifest(card_path):
    """读取卡的原始 manifest（不归一化）；返回 ``(manifest | None, error)``。"""
    path = os.fspath(card_path)
    if os.path.isdir(path):
        manifest_path = os.path.join(path, constants.MANIFEST_PATH)
        if os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8-sig") as handle:
                    data = json.load(handle)
            except (OSError, ValueError, UnicodeError) as exc:
                return None, "读取 manifest.json 失败：%s" % exc
            if not isinstance(data, dict):
                return None, "manifest.json 顶层不是 JSON 对象"
            return data, ""
        # 素材目录（尚无 manifest.json）：按当前规则构建候选 manifest（不落盘）
        try:
            return manifest_mod.build_manifest(path, None), ""
        except Exception as exc:  # noqa: BLE001 - 构建候选 manifest 失败按读取失败处理
            return None, "生成候选 manifest 失败：%s" % exc

    source = container.ZipSource(path)
    try:
        if source.info.error:
            return None, "读取 .lcard 失败：%s" % source.info.error
        location = container.locate_manifest(source.info.entries)
        if location.kind not in ("root", "wrapped"):
            return None, "压缩包里找不到可用的 manifest.json"
        data = source.read(location.rel_path)
        if data is None:
            return None, "读取 manifest.json 失败"
        try:
            parsed = json.loads(data.decode("utf-8-sig"))
        except (UnicodeError, ValueError) as exc:
            return None, "manifest.json 不是合法 JSON：%s" % exc
        if not isinstance(parsed, dict):
            return None, "manifest.json 顶层不是 JSON 对象"
        return parsed, ""
    finally:
        source.close()


# ---------------------------------------------------------------------------
# live2dHint（pack --hint-from）
# ---------------------------------------------------------------------------


def hint_from_live2d(model_dir):
    """从 Live2D 模型目录生成 ``live2dHint``。

    :return: ``{"ok", "hint", "error", "error_kind"}``；``error_kind`` 取值
        ``"live2dkit_missing"``（退出码 2）/ ``"io"``（退出码 3）。
    """
    result = {"ok": False, "hint": None, "error": "", "error_kind": ""}
    live2dkit = _load_live2dkit()
    if live2dkit is None:
        result["error"] = "live2dkit 不可用（未安装或未合入），无法生成 live2dHint"
        result["error_kind"] = "live2dkit_missing"
        return result
    build_hint = getattr(live2dkit, "build_hint", None)
    if not callable(build_hint):
        result["error"] = "live2dkit 缺少 build_hint() 接口"
        result["error_kind"] = "live2dkit_missing"
        return result
    try:
        hint = build_hint(str(model_dir))
    except FileNotFoundError:
        result["error"] = "Live2D 模型目录不存在：%s" % model_dir
        result["error_kind"] = "io"
        return result
    except (NotADirectoryError, ValueError) as exc:
        result["error"] = "无法从该目录生成 live2dHint：%s" % exc
        result["error_kind"] = "io"
        return result
    except Exception as exc:  # noqa: BLE001 - live2dkit 内部错误不把 CLI 打挂
        result["error"] = "live2dkit.build_hint 失败：%s" % exc
        result["error_kind"] = "io"
        return result
    if not isinstance(hint, dict) or not hint:
        result["error"] = "live2dkit.build_hint 返回空结果"
        result["error_kind"] = "io"
        return result
    result["ok"] = True
    result["hint"] = hint
    return result


# ---------------------------------------------------------------------------
# match-live2d
# ---------------------------------------------------------------------------


def _confidence_rank(value):
    return {"high": 0, "medium": 1, "low": 2}.get(value, 3)


def _normalize_candidate(item):
    if not isinstance(item, dict):
        return None
    model_id = item.get("modelId")
    if not isinstance(model_id, str) or not model_id:
        return None
    score = item.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        score = 0
    if isinstance(score, float) and score.is_integer():
        score = int(score)
    basis = item.get("basis")
    if not isinstance(basis, list):
        basis = []
    basis = [entry for entry in basis if isinstance(entry, str)]
    confidence = item.get("confidence")
    if confidence not in ("high", "medium", "low"):
        confidence = "low"
    return {
        "modelId": model_id,
        "score": score,
        "basis": basis,
        "confidence": confidence,
    }


def _write_bindings_fallback(path, card_id, binding):
    """``live2dkit.write_bindings`` 缺失时的最小兜底：合并已有文件后写盘。"""
    doc = {"version": 1, "bindings": {}}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as handle:
                existing = json.load(handle)
            if isinstance(existing, dict) and isinstance(existing.get("bindings"), dict):
                doc = {
                    "version": existing.get("version", 1),
                    "bindings": dict(existing["bindings"]),
                }
                for key, value in existing.items():
                    if key not in ("version", "bindings"):
                        doc[key] = value
        except (OSError, ValueError, UnicodeError):
            return False
    if binding is not None:
        current = doc["bindings"].get(card_id)
        if isinstance(current, dict) and current.get("source") == "user":
            pass
        else:
            doc["bindings"][card_id] = binding
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(doc, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return True


def match_live2d(card_path, models_dir, out_path=""):
    """按 §12.4 匹配卡与 Live2D 模型库，并（可选）写 bindings.json。

    :return: ``{"ok", "card_id", "candidates", "binding", "live2dMatch",
        "bindings_path", "written", "error", "error_kind"}``；
        ``error_kind``：``"live2dkit_missing"`` → CLI 退出码 2，``"io"`` → 3，
        ``"card"`` → 1。
    """
    result = {
        "ok": False,
        "card_id": "",
        "candidates": [],
        "binding": None,
        "live2dMatch": None,
        "bindings_path": os.path.abspath(out_path) if out_path else "",
        "written": False,
        "error": "",
        "error_kind": "",
    }
    live2dkit = _load_live2dkit()
    if live2dkit is None:
        result["error"] = "live2dkit 不可用（未安装或未合入），无法运行 match-live2d"
        result["error_kind"] = "live2dkit_missing"
        return result
    scan_library = getattr(live2dkit, "scan_library", None)
    match = getattr(live2dkit, "match", None)
    write_bindings = getattr(live2dkit, "write_bindings", None)
    if not callable(scan_library) or not callable(match):
        result["error"] = "live2dkit 接口不完整（需要 scan_library / match）"
        result["error_kind"] = "live2dkit_missing"
        return result

    card_manifest, error = read_card_manifest(card_path)
    if card_manifest is None:
        result["error"] = "读取卡片失败：%s" % error
        result["error_kind"] = "card"
        return result
    card_id = card_manifest.get("id")
    if not isinstance(card_id, str):
        card_id = ""
    result["card_id"] = card_id

    try:
        models_index = scan_library(str(models_dir))
    except FileNotFoundError:
        result["error"] = "Live2D 模型库目录不存在：%s" % models_dir
        result["error_kind"] = "io"
        return result
    except (NotADirectoryError, OSError) as exc:
        result["error"] = "扫描 Live2D 模型库失败：%s" % exc
        result["error_kind"] = "io"
        return result
    except ValueError as exc:
        result["error"] = "扫描 Live2D 模型库失败：%s" % exc
        result["error_kind"] = "io"
        return result
    if not isinstance(models_index, dict):
        models_index = {"version": 1, "models": models_index if isinstance(models_index, list) else []}

    try:
        try:
            matched = match(card_id, card_manifest, models_index)
        except TypeError:
            # 兼容旧的两参接口 match(manifest, index)
            matched = match(card_manifest, models_index)
    except Exception as exc:  # noqa: BLE001 - 匹配失败按卡/库错误报告
        result["error"] = "live2dkit.match 失败：%s" % exc
        result["error_kind"] = "card"
        return result
    if isinstance(matched, dict):
        raw_matches = matched.get("matches")
    elif isinstance(matched, list):
        raw_matches = matched
    else:
        raw_matches = []
    if not isinstance(raw_matches, list):
        raw_matches = []
    candidates = []
    seen_ids = set()
    for item in raw_matches:
        normalized = _normalize_candidate(item)
        if normalized is None:
            continue
        if normalized["modelId"] in seen_ids:
            continue
        seen_ids.add(normalized["modelId"])
        candidates.append(normalized)
    candidates.sort(key=lambda item: (-item["score"], _confidence_rank(item["confidence"]), item["modelId"]))
    result["candidates"] = candidates

    top = candidates[0] if candidates else None
    if top is not None:
        result["live2dMatch"] = {
            "modelId": top["modelId"],
            "score": top["score"],
            "basis": list(top["basis"]),
            "confidence": top["confidence"],
        }
    binding = None
    if top is not None and top["confidence"] in ("high", "medium"):
        binding = {
            "modelId": top["modelId"],
            "confidence": top["confidence"],
            "basis": list(top["basis"]),
            "boundAt": manifest_mod.utc_now(),
            "source": "packager",
        }
    result["binding"] = binding

    if out_path:
        try:
            if callable(write_bindings):
                write_bindings(
                    str(out_path),
                    {"version": 1, "bindings": {card_id: binding} if binding else {}},
                )
            else:
                ok = _write_bindings_fallback(str(out_path), card_id, binding)
                if not ok:
                    result["error"] = "写入 bindings 失败：现有文件无法读取（可能已损坏）：%s" % out_path
                    result["error_kind"] = "io"
                    return result
            result["written"] = True
        except ValueError as exc:
            result["error"] = "写入 bindings 失败（现有文件损坏或结构非法）：%s" % exc
            result["error_kind"] = "io"
            return result
        except Exception as exc:  # noqa: BLE001 - IO/权限等
            result["error"] = "写入 bindings 失败：%s" % exc
            result["error_kind"] = "io"
            return result

    result["ok"] = True
    return result
