# -*- coding: utf-8 -*-
"""manifest 构建 / 归一化 / 版本转换。

SPEC 相关章节：

* §2.0 归一化模型（v1 / v2 在内存里只保留一套结构）
* §2.1 顶层字段表
* §2.4 ``contents.avatar``
* §2.5 ``contents.voice``（v2）与 ``contents.vits``（v1）
* §2.6 ``contents.persona`` / ``contents.lines``
* §5.2 规避布局（打包器唯一输出布局）
* §7.1 / §7.2 读取矩阵与 v1 → v2 归一化规则
* §7.3 写 v2 的硬规则

本模块不抛用户可见异常：所有文件读取失败都退化成「读不到」，
由 validate.py 的规则给出对应 error/warning。
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import constants

__all__ = [
    "normalize",
    "build_manifest",
    "to_write_manifest",
    "dumps",
    "is_valid_id",
    "default_id_from_dir",
    "read_sample_rate",
    "find_avatar_entry",
    "utc_now",
]


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def utc_now():
    """当前 UTC 时间的 ISO 8601 形式，例如 ``2026-11-27T13:00:23Z``。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value, default=""):
    """只接受字符串；其余类型回落到 ``default``。"""
    return value if isinstance(value, str) else default


def _number(value):
    """接受正数（int / float），排除 bool；非法返回 0。"""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)) and value > 0:
        return value
    return 0


def _raw_version(raw):
    """取 manifest 的 ``version``；只认 int（bool 不算）且 >= 1。"""
    if not isinstance(raw, dict):
        return None
    value = raw.get("version")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 1 else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _view_hint(value):
    """读取侧：非法/缺失的 viewHint 一律按 ``auto``（CM:1475-1480）。"""
    if isinstance(value, str) and value in constants.VIEW_HINTS:
        return value
    return constants.VIEW_HINT_DEFAULT


def _write_view_hint(value):
    """写入侧：只写 ``bust`` / ``full``，绝不写 ``auto``（SPEC §2.4、D5）。"""
    if isinstance(value, str) and value in ("bust", "full"):
        return value
    return constants.VIEW_HINT_WRITE_DEFAULT


def is_valid_id(value):
    """``id`` 是否满足 ``^[a-z0-9_-]{1,32}$``（SPEC §2.2）。"""
    return isinstance(value, str) and re.fullmatch(constants.ID_PATTERN, value) is not None


def default_id_from_dir(dir_name):
    """从目录名生成缺省 id。

    只做「小写 + 空格转短横线」这种最小变换，**不做静默截断/字符集清洗**
    （SPEC §2.2 明令禁止，旧脚本 ``PACK:57-64`` 是反面教材）。
    目录名是中文时生成的 id 不合法，由调用方报 E2006 让用户填。
    """
    text = (dir_name or "").strip().lower()
    text = re.sub(r"\s+", "-", text)
    return text.strip("-")


# ---------------------------------------------------------------------------
# 归一化（读 v1 / v2 的统一视角，SPEC §2.0、§7.2）
# ---------------------------------------------------------------------------


def normalize(raw):
    """把 v1 或 v2 的 manifest 归一化成 v2 视图（SPEC §2.0、§7.2）。

    返回结构（字段名固定，GUI 可直接展示）::

        {
          "format": "lcard",
          "version": 2,                 # 归一化后的目标版本
          "source_version": 1 | 2 | None,
          "id": "...", "name": "...", "subtitle": "...", "author": "...",
          "createdAt": "...",
          "contents": {
            "avatar": {"present": bool, "type": str, "entry": str, "viewHint": str},
            "voice":  {"present": bool, "dir": str, "sampleRate": number},
            "persona": str | None,
            "lines":   str | None
          }
        }

    判定顺序（CM:1500-1531）：``avatar`` 存在就只看 ``avatar``，``voice`` 存在
    就只看 ``voice``，不再回落 ``live2d`` / ``vits``。
    """
    raw = _dict(raw)
    contents = _dict(raw.get("contents"))

    avatar = {
        "present": False,
        "type": constants.AVATAR_TYPE_DEFAULT,
        "entry": "",
        "viewHint": constants.VIEW_HINT_DEFAULT,
    }
    if "avatar" in contents:
        block = contents.get("avatar")
        if isinstance(block, dict):
            avatar["present"] = True
            avatar["type"] = _text(block.get("type")) or constants.AVATAR_TYPE_DEFAULT
            avatar["entry"] = _text(block.get("entry"))
            avatar["viewHint"] = _view_hint(block.get("viewHint"))
        else:
            # 块存在但不是对象：视为存在但空，交给 E3002 报
            avatar["present"] = True
    elif "live2d" in contents:
        block = contents.get("live2d")
        if isinstance(block, dict) and _text(block.get("entry")):
            # v1 扩展：live2d 也可以写 viewHint（DOC:§7.4、CM:1516）
            avatar.update(
                present=True,
                type=constants.AVATAR_TYPE_DEFAULT,
                entry=_text(block.get("entry")),
                viewHint=_view_hint(block.get("viewHint")),
            )
        # v1 的 live2d.entry 为空 → 整块视为不存在（CM:1511-1517，刻意保留）

    voice = {"present": False, "dir": "", "sampleRate": 0}
    if "voice" in contents:
        block = contents.get("voice")
        voice["present"] = True
        if isinstance(block, dict):
            voice["dir"] = _text(block.get("dir"))
            voice["sampleRate"] = _number(block.get("sampleRate"))
    elif "vits" in contents:
        block = contents.get("vits")
        voice["present"] = True
        if isinstance(block, dict):
            voice["dir"] = _text(block.get("dir"))
            voice["sampleRate"] = _number(block.get("sampleRate"))

    def _relpath_field(key):
        value = contents.get(key)
        if isinstance(value, str) and value.strip():
            return value
        return None

    return {
        "format": raw.get("format"),
        "version": constants.WRITE_FORMAT_VERSION,
        "source_version": _raw_version(raw),
        "id": raw.get("id"),
        "name": raw.get("name"),
        "subtitle": _text(raw.get("subtitle")),
        "author": _text(raw.get("author")),
        "createdAt": _text(raw.get("createdAt")),
        "contents": {
            "avatar": avatar,
            "voice": voice,
            "persona": _relpath_field("persona"),
            "lines": _relpath_field("lines"),
        },
    }


# ---------------------------------------------------------------------------
# 素材目录扫描与 v2 构建（SPEC §5.2、§7.3、§8.4）
# ---------------------------------------------------------------------------


def read_sample_rate(meta_path):
    """从 ``vits/meta.json`` 读 ``sample_rate`` 真值；失败返回 ``None``。

    打包器必须用这个值写 ``contents.voice.sampleRate``（SPEC §5.3 L7）。
    """
    try:
        with open(meta_path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("sample_rate")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value > 0 and float(value).is_integer():
        return int(value)
    return None


def find_avatar_entry(src_dir):
    """扫描素材目录，返回 ``*.model3.json`` 的相对路径（posix）；没有返回 ``None``。

    优先 ``live2d/*.model3.json``（SPEC §8.4 第 1 条），没有就整棵目录找；
    多个候选取名字排序后的第一个（保证打包结果可复现）。
    """
    root = Path(src_dir)
    preferred = root / "live2d"
    candidates = []
    if preferred.is_dir():
        candidates = sorted(preferred.glob("*" + constants.MODEL3_SUFFIX))
    if not candidates:
        candidates = sorted(root.rglob("*" + constants.MODEL3_SUFFIX))
    for path in candidates:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue
        return rel
    return None


def build_manifest(src_dir, meta=None):
    """按 SPEC §5.2 生成 v2 manifest（打包器唯一输出形态）。

    ``meta`` 是用户填的 ``{"id","name","subtitle","author","view_hint"}``：
    缺省时 ``id`` / ``name`` 从目录名生成；``id`` 不做任何清洗（非法就交给
    校验报 E2006），``view_hint`` 只接受 ``bust`` / ``full``。

    本函数不抛异常：``vits/meta.json`` 读不到时省略 ``sampleRate``，
    由后续规则报 E3010/E3011/E5003。
    """
    root = Path(src_dir)
    meta = _dict(meta)
    dir_name = root.name or "card"

    card_id = _text(meta.get("id")).strip() or default_id_from_dir(dir_name)
    name = _text(meta.get("name")).strip() or dir_name
    subtitle = _text(meta.get("subtitle"))
    author = _text(meta.get("author"))

    contents = {}

    avatar_entry = find_avatar_entry(root)
    if avatar_entry:
        contents["avatar"] = {
            "type": constants.AVATAR_TYPE_DEFAULT,
            "entry": avatar_entry,
            "viewHint": _write_view_hint(meta.get("view_hint")),
        }

    voice_dir = root / constants.VOICE_DIR_DEFAULT
    has_voice_dir = voice_dir.is_dir()
    if has_voice_dir:
        voice_block = {"dir": constants.VOICE_DIR_DEFAULT}
        sample_rate = read_sample_rate(voice_dir / constants.VOICE_META_FILE)
        if sample_rate:
            voice_block["sampleRate"] = sample_rate
        contents["voice"] = voice_block

    root_persona = root / constants.PERSONA_FILE
    if root_persona.is_file():
        contents["persona"] = constants.PERSONA_FILE

    mirror_rel = constants.VOICE_DIR_DEFAULT + "/" + constants.VOICE_LINES_FILE
    root_lines = root / constants.VOICE_LINES_FILE
    voice_lines = voice_dir / constants.VOICE_LINES_FILE
    if has_voice_dir:
        if root_lines.is_file() or voice_lines.is_file():
            contents["lines"] = mirror_rel
    elif root_lines.is_file():
        # 没有语音目录时诚实指向根目录那份；这种卡本来就会被 E3006 拦下
        contents["lines"] = constants.VOICE_LINES_FILE

    return {
        "format": constants.FORMAT_VALUE,
        "version": constants.WRITE_FORMAT_VERSION,
        "id": card_id,
        "name": name,
        "subtitle": subtitle,
        "author": author,
        "createdAt": utc_now(),
        "contents": contents,
    }


# ---------------------------------------------------------------------------
# 写盘用的序列化（与 SPEC §1.5 的示例一致：UTF-8、缩进 2、ensure_ascii=False）
# ---------------------------------------------------------------------------


def dumps(manifest_obj):
    """把 manifest 序列化成 UTF-8 字节（无 BOM，中文不转义）。"""
    text = json.dumps(manifest_obj, ensure_ascii=False, indent=2)
    return text.encode("utf-8")


# 供 validate.py 复用：把归一化结果转回可写 manifest（重打包时用）
def to_write_manifest(normalized, meta=None):
    """把归一化视图转回 v2 可写 manifest（缺字段以 ``meta`` 兜底）。"""
    normalized = _dict(normalized)
    meta = _dict(meta)
    contents = _dict(normalized.get("contents"))
    avatar = _dict(contents.get("avatar"))
    voice = _dict(contents.get("voice"))

    out_contents = {}
    if avatar.get("present") and _text(avatar.get("entry")):
        out_contents["avatar"] = {
            "type": _text(avatar.get("type")) or constants.AVATAR_TYPE_DEFAULT,
            "entry": _text(avatar.get("entry")),
            "viewHint": _write_view_hint(avatar.get("viewHint")),
        }
    if voice.get("present"):
        block = {"dir": _text(voice.get("dir")) or constants.VOICE_DIR_DEFAULT}
        sample_rate = _number(voice.get("sampleRate"))
        if sample_rate:
            block["sampleRate"] = sample_rate
        out_contents["voice"] = block
    if _text(contents.get("persona")):
        out_contents["persona"] = _text(contents.get("persona"))
    if _text(contents.get("lines")):
        out_contents["lines"] = _text(contents.get("lines"))

    return {
        "format": constants.FORMAT_VALUE,
        "version": constants.WRITE_FORMAT_VERSION,
        "id": _text(normalized.get("id")) or _text(meta.get("id")),
        "name": _text(normalized.get("name")) or _text(meta.get("name")),
        "subtitle": _text(normalized.get("subtitle")),
        "author": _text(normalized.get("author")),
        "createdAt": _text(normalized.get("createdAt")) or utc_now(),
        "contents": out_contents,
    }
