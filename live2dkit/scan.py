# -*- coding: utf-8 -*-
"""live2dkit.scan —— 扫描用户 Live2D 模型库，产出 §12.3 ``models.json`` 并生成 §12.2 ``live2dHint``。

纯标准库实现。所有 JSON 读取都使用 ``utf-8-sig``（兼容 BOM —— 真实素材
``hk416.xklive.json`` 就带 UTF-8 BOM）。

目录布局（见 README「扫描规则」）：
    <models_dir>/<modelId>/<name>.model3.json          # 标准库布局
    <models_dir>/<cardDir>/live2d/<name>.model3.json   # v2 卡/素材布局，modelId = <cardDir>
    <models_dir>/<name>.model3.json                    # 直接把模型目录当库根，modelId = 目录名
"""

from __future__ import annotations

import hashlib
import json
import os

__all__ = [
    "scan_library",
    "build_hint",
    "compute_param_sig",
    "canonical_params",
    "entry_stem",
    "GENERIC_DIR_NAMES",
]

MODELS_VERSION = 1
MODEL_SOURCE = "user"

#: 参数来源分层（也是跨模型可比性的分层）。
PARAM_SOURCE_CDI3 = "cdi3"      # *.cdi3.json：完整权威参数表
PARAM_SOURCE_XKLIVE = "xklive"  # *.xklive.json：VTube Studio 式「表情追踪映射」，只覆盖被映射的参数
PARAM_SOURCE_MODEL3 = "model3"  # model3.json 的 Groups + motion3 曲线里出现过的参数（弱推断）
PARAM_SOURCE_NONE = "none"      # 完全拿不到

#: 这些目录名是通用布局名，不当作模型名参与匹配。
GENERIC_DIR_NAMES = frozenset({"live2d"})
#: 扫描时跳过的目录名（隐藏目录另按 "." 前缀跳过）。
_SKIP_DIR_NAMES = frozenset({"__pycache__", "node_modules"})

MODEL3_SUFFIX = ".model3.json"
CDI3_SUFFIX = ".cdi3.json"
XKLIVE_SUFFIX = ".xklive.json"
FORCARD_NAME = "forCard.txt"


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def entry_stem(entry_name):
    """``"hk416.model3.json"`` → ``"hk416"``（也接受带路径的写法）。"""
    if not isinstance(entry_name, str):
        return ""
    base = os.path.basename(entry_name.replace("\\", "/").rstrip("/"))
    if base.lower().endswith(MODEL3_SUFFIX):
        return base[: -len(MODEL3_SUFFIX)]
    return os.path.splitext(base)[0]


def canonical_params(values):
    """去空白、去重、按码点排序后的参数 id 列表（paramSig 的规范输入）。"""
    seen = set()
    if isinstance(values, (list, tuple, set, frozenset)):
        for item in values:
            if isinstance(item, str):
                pid = item.strip()
                if pid:
                    seen.add(pid)
    return sorted(seen)


def compute_param_sig(params):
    """``sha1:`` + SHA1(``"\\n".join(sorted(unique(params)))`` 的 UTF-8 字节)。

    参数为空 → ``None``（空集合没有可比性，不能互相判等）。
    """
    ids = canonical_params(params)
    if not ids:
        return None
    digest = hashlib.sha1("\n".join(ids).encode("utf-8")).hexdigest()
    return "sha1:" + digest


def _read_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _list_files(root, suffix):
    """列 root 下（非递归）以 suffix 结尾的文件，按 casefold 排序。"""
    try:
        names = os.listdir(root)
    except OSError:
        return []
    hits = []
    for name in names:
        if name.lower().endswith(suffix):
            path = os.path.join(root, name)
            if os.path.isfile(path):
                hits.append(path)
    return sorted(hits, key=lambda p: (os.path.basename(p).casefold(), os.path.basename(p)))


def _paired_first(files, stem, suffix):
    """优先返回与 model3 条目同名的 sidecar（``<stem>.cdi3.json``）。"""
    if stem:
        wanted = (stem + suffix).casefold()
        for path in files:
            if os.path.basename(path).casefold() == wanted:
                return [path] + [p for p in files if p != path]
    return list(files)


def _safe_resolve(root, rel):
    """把 model3 里的相对路径安全地拼到 root 下；绝对路径 / ``..`` 一律拒绝。"""
    if not isinstance(rel, str):
        return None
    rel = rel.strip().replace("\\", "/")
    if not rel or rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
        return None
    parts = []
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    return os.path.join(root, *parts)


def _unique_strings(values):
    """去空白、大小写不敏感去重，保留首次出现的写法与顺序。"""
    out = []
    seen = set()
    if not isinstance(values, (list, tuple, set, frozenset)):
        return out
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


# --------------------------------------------------------------------------- #
# 参数来源：cdi3 > xklive > model3(Groups + motions) > none
# --------------------------------------------------------------------------- #
def _load_xklive_data(root, stem):
    """读第一个能解析成 dict 的 ``*.xklive.json``；读不到返回 None。"""
    for path in _paired_first(_list_files(root, XKLIVE_SUFFIX), stem, XKLIVE_SUFFIX):
        try:
            data = _read_json(path)
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _xklive_params(data):
    """从 xklive.json 的 ``Parameters`` 取 Live2D 参数 id。

    真实 hk416.xklive.json 的每项是映射表：``Input`` 是面捕输入（FaceAngleX…），
    ``Output`` 才是 Live2D 参数（ParamAngleX…）。优先取 ``Output``，其次 ``Id``/``Name``。
    """
    if not isinstance(data, dict):
        return []
    raw = data.get("Parameters")
    collected = []
    if isinstance(raw, list):
        for item in raw:
            pid = None
            if isinstance(item, str):
                pid = item
            elif isinstance(item, dict):
                for key in ("Output", "output", "Id", "id", "Name", "name"):
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        pid = value
                        break
            if isinstance(pid, str) and pid.strip():
                collected.append(pid.strip())
    return canonical_params(collected)


def _load_cdi3_ids(root, stem):
    """读 ``*.cdi3.json``：标准格式 ``{"Parameters": [{"Id": "ParamAngleX", ...}, ...]}``。"""
    for path in _paired_first(_list_files(root, CDI3_SUFFIX), stem, CDI3_SUFFIX):
        try:
            data = _read_json(path)
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        raw = data.get("Parameters")
        collected = []
        if isinstance(raw, list):
            for item in raw:
                pid = None
                if isinstance(item, str):
                    pid = item
                elif isinstance(item, dict):
                    for key in ("Id", "id", "Name", "name"):
                        value = item.get(key)
                        if isinstance(value, str) and value.strip():
                            pid = value
                            break
                if isinstance(pid, str) and pid.strip():
                    collected.append(pid.strip())
        ids = canonical_params(collected)
        if ids:
            return ids
    return []


def _group_params(model3):
    """model3.json 的 ``Groups`` 里 Target=Parameter 的 Ids。"""
    collected = []
    groups = model3.get("Groups")
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            target = group.get("Target")
            if isinstance(target, str) and target.strip() and target.strip() != "Parameter":
                continue
            ids = group.get("Ids")
            if isinstance(ids, list):
                for pid in ids:
                    if isinstance(pid, str) and pid.strip():
                        collected.append(pid.strip())
    return collected


def _motion_files(model3):
    """model3.json ``FileReferences.Motions`` 引用的 motion3 相对路径（保持出现顺序）。"""
    refs = model3.get("FileReferences")
    if not isinstance(refs, dict):
        return []
    motions = refs.get("Motions")
    files = []
    if isinstance(motions, dict):
        for group in motions.values():
            entries = group if isinstance(group, list) else [group]
            for item in entries:
                if isinstance(item, dict):
                    rel = item.get("File")
                    if isinstance(rel, str) and rel.strip():
                        files.append(rel.strip())
    elif isinstance(motions, list):
        for item in motions:
            if isinstance(item, dict):
                rel = item.get("File")
                if isinstance(rel, str) and rel.strip():
                    files.append(rel.strip())
    return files


def _params_from_motion(path):
    """motion3.json 里 ``Target == "Parameter"`` 的曲线 Id。坏文件直接跳过。"""
    try:
        data = _read_json(path)
    except (OSError, ValueError, UnicodeDecodeError):
        return set()
    out = set()
    if isinstance(data, dict):
        curves = data.get("Curves")
        if isinstance(curves, list):
            for curve in curves:
                if isinstance(curve, dict) and curve.get("Target") == "Parameter":
                    pid = curve.get("Id")
                    if isinstance(pid, str) and pid.strip():
                        out.add(pid.strip())
    return out


def _model3_params(model3, model_root):
    collected = set(_group_params(model3))
    for rel in _motion_files(model3):
        path = _safe_resolve(model_root, rel)
        if path is not None:
            collected.update(_params_from_motion(path))
    return canonical_params(collected)


# --------------------------------------------------------------------------- #
# 其他字段
# --------------------------------------------------------------------------- #
def _moc_version(model_root, refs):
    """读 .moc3 文件头的版本字节（magic ``MOC3`` 之后第 5 个字节）；拿不到返回 None。"""
    candidates = []
    moc = refs.get("Moc") if isinstance(refs, dict) else None
    if isinstance(moc, str) and moc.strip():
        path = _safe_resolve(model_root, moc)
        if path is not None:
            candidates.append(path)
    candidates.extend(_list_files(model_root, ".moc3"))
    seen = set()
    for path in candidates:
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        try:
            with open(path, "rb") as handle:
                head = handle.read(5)
        except OSError:
            continue
        if len(head) >= 5 and head[:4] == b"MOC3":
            return int(head[4])
    return None


def _read_forcard(model_root):
    """模型目录里的 ``forCard.txt``（去首尾空白），没有/为空/读不了返回 None。"""
    path = os.path.join(model_root, FORCARD_NAME)
    if not os.path.isfile(path):
        try:
            for name in os.listdir(model_root):
                if name.casefold() == FORCARD_NAME.casefold():
                    candidate = os.path.join(model_root, name)
                    if os.path.isfile(candidate):
                        path = candidate
                        break
        except OSError:
            return None
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


# --------------------------------------------------------------------------- #
# 单个模型 → models.json 条目
# --------------------------------------------------------------------------- #
def _describe_model(model_root, model3_path, model_id, rel_dir):
    """解析一个模型目录；model3.json 读不了/不是对象 → 抛异常（由调用方记账）。"""
    model3 = _read_json(model3_path)
    if not isinstance(model3, dict):
        raise ValueError("model3.json 顶层必须是 JSON 对象")
    refs = model3.get("FileReferences")
    if not isinstance(refs, dict):
        refs = {}

    entry_name = os.path.basename(model3_path)
    stem = entry_stem(entry_name)

    # 动作组 = FileReferences.Motions 的键（跳过空键）
    motion_groups = []
    motions = refs.get("Motions")
    if isinstance(motions, dict):
        seen_groups = set()
        for key in sorted(motions.keys(), key=lambda k: (str(k).casefold(), str(k))):
            if not isinstance(key, str):
                continue
            name = key.strip()
            if not name:
                continue
            folded = name.casefold()
            if folded in seen_groups:
                continue
            seen_groups.add(folded)
            motion_groups.append(name)

    # 贴图数 = FileReferences.Textures 数组长度
    textures_raw = refs.get("Textures")
    textures = len(textures_raw) if isinstance(textures_raw, list) else 0

    # 名字：xklive.Name > model3.Name > model3 文件名 stem
    xklive_data = _load_xklive_data(model_root, stem)
    name = None
    if isinstance(xklive_data, dict):
        value = xklive_data.get("Name")
        if isinstance(value, str) and value.strip():
            name = value.strip()
    if not name:
        value = model3.get("Name")
        if isinstance(value, str) and value.strip():
            name = value.strip()
    if not name:
        name = stem

    # 参数优先级：cdi3 > xklive > model3(Groups+motions) > []
    params = []
    param_source = PARAM_SOURCE_NONE
    ids = _load_cdi3_ids(model_root, stem)
    if ids:
        params, param_source = ids, PARAM_SOURCE_CDI3
    else:
        ids = _xklive_params(xklive_data)
        if ids:
            params, param_source = ids, PARAM_SOURCE_XKLIVE
        else:
            ids = _model3_params(model3, model_root)
            if ids:
                params, param_source = ids, PARAM_SOURCE_MODEL3

    entry = {
        "modelId": model_id,
        "name": name,
        "dir": rel_dir,
        "entry": entry_name,
        "params": params,
        "motionGroups": motion_groups,
        "paramSig": compute_param_sig(params),
        "textures": textures,
        "mocVersion": _moc_version(model_root, refs),
        "source": MODEL_SOURCE,
        "paramSource": param_source,
    }
    forcard = _read_forcard(model_root)
    if forcard:
        entry["forCard"] = forcard
    return entry


# --------------------------------------------------------------------------- #
# 扫描
# --------------------------------------------------------------------------- #
def _discover(lib_root):
    """递归找 *.model3.json，按顶层目录分组，每个 modelId 只留一个模型。

    - modelId = 相对 lib_root 的顶层目录名（模型根就是 lib_root 时取 lib_root 目录名）。
    - 同一顶层目录下有多个 model3.json（嵌套变体，如 destroy/ 与 normal/）时，
      取路径最浅的一个；同深度按路径排序取第一个（README「已知限制」有说明）。
    """
    candidates = []
    for dirpath, dirnames, filenames in os.walk(lib_root):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in _SKIP_DIR_NAMES
        )
        hits = sorted(f for f in filenames if f.lower().endswith(MODEL3_SUFFIX))
        for filename in hits:
            rel = os.path.relpath(dirpath, lib_root)
            if rel == ".":
                rel_dir = "."
                parts = []
                base = os.path.basename(lib_root.rstrip(os.sep)) or "model"
                if base.casefold() in GENERIC_DIR_NAMES:
                    # 库根恰好是名为 live2d 的模型目录（如 .../hk416_src/live2d）：
                    # 模型 id 取上级目录名，与 build_hint(路径) 的推导保持一致。
                    parent = os.path.dirname(lib_root.rstrip(os.sep))
                    if parent:
                        base = os.path.basename(parent) or base
                model_id = base
            else:
                parts = rel.replace("\\", "/").split("/")
                rel_dir = "/".join(parts)
                model_id = parts[0]
            candidates.append({
                "modelId": model_id,
                "root": dirpath,
                "model3": os.path.join(dirpath, filename),
                "relDir": rel_dir,
                "depth": len(parts),
            })
    best = {}
    for cand in candidates:
        key = cand["modelId"]
        current = best.get(key)
        if current is None or (
            cand["depth"], cand["model3"].casefold()
        ) < (
            current["depth"], current["model3"].casefold()
        ):
            best[key] = cand
    return sorted(best.values(), key=lambda c: (c["modelId"].casefold(), c["modelId"]))


def scan_library(models_dir):
    """扫描 ``models_dir`` 下的 Live2D 模型 → §12.3 ``models.json`` 结构。

    返回::

        {"version": 1, "models": [entry, ...]}

    只有存在扫描失败（坏 JSON 等）时才多一个顶层 ``"errors"`` 键。
    单个坏模型不会拖垮整库：被记录到 ``errors`` 并跳过。
    ``models_dir`` 不存在 → ``FileNotFoundError``；不是目录 → ``NotADirectoryError``。
    """
    if models_dir is None:
        raise TypeError("scan_library 需要模型库目录路径")
    root = os.fspath(models_dir)
    if not os.path.exists(root):
        raise FileNotFoundError("模型库目录不存在: %s" % root)
    if not os.path.isdir(root):
        raise NotADirectoryError("不是目录: %s" % root)
    root = os.path.abspath(root)

    models = []
    errors = []
    for cand in _discover(root):
        try:
            entry = _describe_model(cand["root"], cand["model3"], cand["modelId"], cand["relDir"])
        except Exception as exc:  # noqa: BLE001 —— 单个坏模型跳过并记账
            errors.append({
                "modelId": cand["modelId"],
                "dir": cand["relDir"],
                "error": "%s: %s" % (type(exc).__name__, exc),
            })
            continue
        models.append(entry)

    doc = {"version": MODELS_VERSION, "models": models}
    if errors:
        doc["errors"] = errors
    return doc


# --------------------------------------------------------------------------- #
# live2dHint
# --------------------------------------------------------------------------- #
def _resolve_hint_source(entry_or_model_dir):
    """模型目录 / model3.json 路径 → ``(model_root, model3_path, base_dir)``。"""
    raw = os.fspath(entry_or_model_dir)
    path = os.path.abspath(raw)
    if os.path.isfile(path):
        if not path.lower().endswith(MODEL3_SUFFIX):
            raise ValueError("不是 .model3.json 文件: %s" % raw)
        root = os.path.dirname(path)
        return root, path, root
    if not os.path.isdir(path):
        raise FileNotFoundError("路径不存在: %s" % raw)
    direct = [
        f for f in sorted(os.listdir(path))
        if f.lower().endswith(MODEL3_SUFFIX) and os.path.isfile(os.path.join(path, f))
    ]
    if direct:
        return path, os.path.join(path, direct[0]), path
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in _SKIP_DIR_NAMES
        )
        hits = sorted(f for f in filenames if f.lower().endswith(MODEL3_SUFFIX))
        if hits:
            found = os.path.join(dirpath, hits[0])
            return dirpath, found, path
    raise ValueError("目录下没有 *.model3.json: %s" % raw)


def _hint_model_id(base_dir, model_root):
    """给 build_hint(路径) 推导 modelId，与 scan_library 的规则保持一致。"""
    base = os.path.basename(model_root.rstrip(os.sep)) or "model"
    if os.path.abspath(base_dir) == os.path.abspath(model_root):
        if base.casefold() in GENERIC_DIR_NAMES and os.path.dirname(model_root):
            return os.path.basename(os.path.dirname(model_root))
        return base
    rel = os.path.relpath(model_root, base_dir)
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if parts:
        top = parts[0]
        if top.casefold() in GENERIC_DIR_NAMES and os.path.dirname(model_root):
            return os.path.basename(os.path.dirname(model_root))
        return top
    if base.casefold() in GENERIC_DIR_NAMES and os.path.dirname(model_root):
        return os.path.basename(os.path.dirname(model_root))
    return base


def build_hint(entry_or_model_dir, include_params=True):
    """生成 §12.2 的 ``live2dHint``。

    入参可以是 ``models.json`` 里的一条 entry（dict），也可以是模型目录路径 /
    ``.model3.json`` 路径（此时现场扫描该模型）。

    返回字段（§12.2 必选 + 两个可选扩展）::

        {
          "names": [...],             # 名的候选：name / modelId / 条目 stem / 目录名
          "motionGroups": [...],      # model3.json Motions 的键
          "paramSig": "sha1:…"|null,
          "textureCount": int,
          "preferredModelId": str,    # 仅当有 modelId 时出现
          "params": [...],            # 扩展：排序去重后的参数 id 列表（Jaccard 指纹要用；include_params=False 时省略）
          "paramSource": "cdi3"|"xklive"|"model3"|"none"|"unknown"  # 扩展：参数来源
        }
    """
    if isinstance(entry_or_model_dir, dict):
        entry = dict(entry_or_model_dir)
    else:
        model_root, model3_path, base_dir = _resolve_hint_source(entry_or_model_dir)
        model_id = _hint_model_id(base_dir, model_root)
        entry = _describe_model(model_root, model3_path, model_id, ".")

    name_candidates = [entry.get("name")]
    model_id_value = entry.get("modelId")
    if isinstance(model_id_value, str) and model_id_value.strip().casefold() not in GENERIC_DIR_NAMES:
        name_candidates.append(model_id_value)
    entry_name = entry.get("entry")
    if isinstance(entry_name, str) and entry_name.strip():
        name_candidates.append(entry_stem(entry_name))
    dir_value = entry.get("dir")
    if isinstance(dir_value, str):
        for part in dir_value.replace("\\", "/").split("/"):
            if part and part != "." and part.casefold() not in GENERIC_DIR_NAMES:
                name_candidates.append(part)
    names = _unique_strings(name_candidates)

    motion_groups = _unique_strings(entry.get("motionGroups"))

    texture_count = 0
    for key in ("textures", "textureCount"):
        value = entry.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            texture_count = max(0, value)
            break
        if isinstance(value, float) and value.is_integer():
            texture_count = max(0, int(value))
            break

    # 卡只给 paramSig 不给 params 时，按 params 现算（跨模型算法一致，可比）
    params = canonical_params(entry.get("params"))
    param_sig = entry.get("paramSig")
    if isinstance(param_sig, str) and param_sig.strip():
        param_sig = param_sig.strip()
    else:
        param_sig = compute_param_sig(params)

    param_source = entry.get("paramSource")
    if isinstance(param_source, str) and param_source.strip():
        param_source = param_source.strip()
    else:
        param_source = "unknown" if params else PARAM_SOURCE_NONE

    hint = {
        "names": names,
        "motionGroups": motion_groups,
        "paramSig": param_sig,
        "textureCount": texture_count,
    }
    model_id = entry.get("modelId")
    if isinstance(model_id, str) and model_id.strip():
        hint["preferredModelId"] = model_id.strip()
    if include_params:
        hint["params"] = params
    hint["paramSource"] = param_source
    return hint
