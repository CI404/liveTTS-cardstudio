# -*- coding: utf-8 -*-
"""manifest 构建 / 归一化 / 版本转换（v1 / v2 / v3 读取，v2 / v3 写入）。

SPEC 相关章节：

* §2.0 归一化模型（v1 / v2 在内存里只保留一套结构）
* §2.1 顶层字段表
* §2.4 ``contents.avatar``
* §2.5 ``contents.voice``（v2）与 ``contents.vits``（v1）
* §2.6 ``contents.persona`` / ``contents.lines``
* §5.2 规避布局（打包器唯一输出布局）
* §7.1 / §7.2 读取矩阵与 v1 → v2 归一化规则
* §7.3 写 v2 的硬规则
* PACKER_HANDOFF §12.2 卡 v3：``contents.anim`` / ``contents.live2dHint``
* PACKER_ALIGN_v3 D1/D4：写 v3（默认）；读继续兼容 v1/v2；Live2D 卡仍写 v2
* CARDSTUDIO_REQUEST_v2.2 §1：v3 顶层 ``language``（ja / zh / other），由
  :mod:`core.language` 从 ``vits/meta.json`` 符号表推出；显式声明可覆盖

本模块不抛用户可见异常：所有文件读取失败都退化成「读不到」，
由 validate.py 的规则给出对应 error/warning。
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import constants
from . import language as language_mod
from . import pmxlayout

__all__ = [
    "normalize",
    "build_manifest",
    "build_manifest_info",
    "resolve_format",
    "to_write_manifest",
    "dumps",
    "is_valid_id",
    "default_id_from_dir",
    "read_sample_rate",
    "read_voice_meta",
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
    """把 v1 / v2 / v3 的 manifest 归一化到统一视图（SPEC §2.0、§7.2、HANDOFF §12.2）。

    返回结构（字段名固定，GUI 可直接展示）::

        {
          "format": "lcard",
          "version": 2 | 3,             # 归一化后的结构版本：v1/v2 → 2，v3 → 3
          "source_version": 1 | 2 | 3 | None,
          "id": "...", "name": "...", "subtitle": "...", "author": "...",
          "createdAt": "...",
          "language": "ja" | "zh" | "other" | "",   # 原样读取；缺省为空串
          "contents": {
            "avatar": {"present": bool, "type": str, "entry": str, "viewHint": str},
            "voice":  {"present": bool, "dir": str, "sampleRate": number},
            "persona": str | None,
            "lines":   str | None,
            "anim":    {"present", "type", "model", "motion", "idle", "rig",
                        "expressions", "materials", "idleBaked",
                        "expressionsMap", "hide"},
            "live2dHint": {"present", "names", "motionGroups", "paramSig",
                           "textureCount", "preferredModelId", "params", "paramSource"}
          }
        }

    判定顺序（CM:1500-1531）：``avatar`` 存在就只看 ``avatar``，``voice`` 存在
    就只看 ``voice``，不再回落 ``live2d`` / ``vits``。``contents.anim`` /
    ``contents.live2dHint`` 在 v1/v2 里出现时也照样归一化（运行时 2026-12-12 起
    的 v2 卡就带 ``contents.anim``；路径一致性校验 E8003 对它们同样生效）。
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

    # -- v3：contents.anim（pmx / gltf / image；live2d 由 E8001 拒绝） ----------
    anim = {
        "present": False,
        "type": "",
        "model": "",
        "motion": "",
        "idle": "",
        "rig": "",
        "expressions": "",
        "materials": "",
        "idleBaked": "",
        "expressionsMap": {},
        "hide": [],
    }
    if "anim" in contents:
        block = contents.get("anim")
        anim["present"] = True
        if isinstance(block, dict):
            anim["type"] = _text(block.get("type"))
            for key in ("model", "motion", "idle", "rig", "expressions", "materials", "idleBaked"):
                anim[key] = _text(block.get(key))
            mapping = block.get("expressionsMap")
            if isinstance(mapping, dict):
                anim["expressionsMap"] = {
                    key: value
                    for key, value in mapping.items()
                    if isinstance(key, str) and isinstance(value, str)
                }
            hide = block.get("hide")
            if isinstance(hide, list):
                anim["hide"] = [item for item in hide if isinstance(item, str)]

    # -- v3：contents.live2dHint（仅元信息，不含模型文件） ---------------------
    hint = {
        "present": False,
        "names": [],
        "motionGroups": [],
        "paramSig": "",
        "textureCount": 0,
        "preferredModelId": "",
        "params": [],
        "paramSource": "",
    }
    if "live2dHint" in contents:
        block = contents.get("live2dHint")
        if isinstance(block, dict):
            hint["present"] = True
            for key in ("names", "motionGroups", "params"):
                value = block.get(key)
                if isinstance(value, list):
                    hint[key] = [item for item in value if isinstance(item, str)]
            hint["paramSig"] = _text(block.get("paramSig"))
            hint["preferredModelId"] = _text(block.get("preferredModelId"))
            hint["paramSource"] = _text(block.get("paramSource"))
            count = block.get("textureCount")
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                hint["textureCount"] = count

    source_version = _raw_version(raw)
    normalized_version = (
        constants.WRITE_FORMAT_VERSION
        if (source_version or 0) >= constants.WRITE_FORMAT_VERSION
        else constants.V2_FORMAT_VERSION
    )
    return {
        "format": raw.get("format"),
        "version": normalized_version,
        "source_version": source_version,
        "id": raw.get("id"),
        "name": raw.get("name"),
        "subtitle": _text(raw.get("subtitle")),
        "author": _text(raw.get("author")),
        "createdAt": _text(raw.get("createdAt")),
        "language": _text(raw.get("language")),
        "contents": {
            "avatar": avatar,
            "voice": voice,
            "persona": _relpath_field("persona"),
            "lines": _relpath_field("lines"),
            "anim": anim,
            "live2dHint": hint,
        },
    }


# ---------------------------------------------------------------------------
# 素材目录扫描与 v2 构建（SPEC §5.2、§7.3、§8.4）
# ---------------------------------------------------------------------------


def read_sample_rate(meta_path):
    """从 ``vits/meta.json`` 读 ``sample_rate`` 真值；失败返回 ``None``。

    打包器必须用这个值写 ``contents.voice.sampleRate``（SPEC §5.3 L7）。
    """
    data = read_voice_meta(meta_path)
    if data is None:
        return None
    value = data.get("sample_rate")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value > 0 and float(value).is_integer():
        return int(value)
    return None


def read_voice_meta(meta_path):
    """读 ``vits/meta.json`` 顶层对象；读不到/非法/非对象返回 ``None``（不抛异常）。"""
    try:
        with open(meta_path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def _resolve_manifest_language(explicit, meta, source_manifest, inferred):
    """决定 v3 的 ``manifest.language``。

    优先级：显式 ``language`` 参数 > ``meta["language"]`` > 源目录已有
    ``manifest.json`` 的顶层 ``language`` > 从 ``vits/meta.json`` 推断的值。
    显式参数 / ``meta["language"]`` 非法抛 ``ValueError``（调用方编程错误）；
    源 manifest 里的非法值原样带入候选 manifest，由校验报 E8104。
    """
    raw = explicit if explicit not in (None, "") else meta.get("language")
    if raw is not None and raw != "":
        if not language_mod.is_language_value(raw):
            raise ValueError("language 只能是 ja / zh / other，收到：%r" % (raw,))
        return raw
    if isinstance(source_manifest, dict):
        inherited = source_manifest.get("language")
        if isinstance(inherited, str) and inherited:
            return inherited
    return inferred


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


def resolve_format(value):
    """把 ``--format`` / ``meta["format"]`` 归一化成 ``"auto"`` / ``"2"`` / ``"3"``。

    接受 ``auto`` / ``2`` / ``3`` / ``v2`` / ``v3`` / ``None``；其它值抛 ``ValueError``
    （编程错误 / 用户参数错误，由 CLI 的 choices 拦截）。
    """
    if value is None:
        return constants.FORMAT_AUTO
    if isinstance(value, bool):
        raise ValueError("format 只能是 auto / 2 / 3")
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip().lower()
    else:
        raise ValueError("format 只能是 auto / 2 / 3")
    if text in ("", constants.FORMAT_AUTO):
        return constants.FORMAT_AUTO
    if text.startswith("v"):
        text = text[1:]
    if text in ("2", "3"):
        return text
    raise ValueError("format 只能是 auto / 2 / 3，收到：%r" % (value,))


def _sanitize_anim(block):
    """从用户给的 ``meta["anim"]`` 里挑出已知字段（类型不对的字段丢掉）。"""
    anim = {}
    if not isinstance(block, dict):
        return anim
    for key in constants.ANIM_KNOWN_KEYS:
        if key not in block:
            continue
        value = block[key]
        if key == "expressionsMap":
            if isinstance(value, dict):
                cleaned = {
                    name: morph
                    for name, morph in value.items()
                    if isinstance(name, str) and isinstance(morph, str)
                }
                if cleaned:
                    anim[key] = cleaned
        elif key == "hide":
            if isinstance(value, list):
                anim[key] = [item for item in value if isinstance(item, str)]
        elif isinstance(value, str) and value.strip():
            anim[key] = value
    return anim


def _sanitize_hint(block):
    """过滤 live2dHint 的已知字段；空结果返回 ``{}``（视为没有 hint）。"""
    if not isinstance(block, dict):
        return {}
    hint = {}
    for key in constants.LIVE2D_HINT_KEYS:
        if key not in block:
            continue
        value = block[key]
        if key in ("names", "motionGroups", "params"):
            if isinstance(value, list):
                hint[key] = [item for item in value if isinstance(item, str)]
        elif key == "textureCount":
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                hint[key] = value
        elif isinstance(value, str) and value.strip():
            hint[key] = value
    return hint


def _voice_persona_lines(root, contents):
    """填 v2/v3 共用的 voice / persona / lines（布局规则与 SPEC §5.2 一致）。"""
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
        # 没有语音目录时诚实指向根目录那份；v2 会被 E3006 拦下，v3 允许纯语音/3D 卡
        contents["lines"] = constants.VOICE_LINES_FILE


def _source_manifest(root):
    """读取素材目录里已有的 ``manifest.json``（防御性；不参与 id/name 生成）。"""
    path = Path(root) / constants.MANIFEST_PATH
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def _source_is_v3(source_manifest):
    """素材目录已有 v3 卡痕迹（version >= 3 / contents.anim / contents.live2dHint）。"""
    if not isinstance(source_manifest, dict):
        return False
    version = source_manifest.get("version")
    if (
        isinstance(version, int)
        and not isinstance(version, bool)
        and version >= constants.WRITE_FORMAT_VERSION
    ):
        return True
    contents = source_manifest.get("contents")
    if isinstance(contents, dict) and ("anim" in contents or "live2dHint" in contents):
        return True
    return False


def build_manifest_info(
    src_dir, meta=None, *, fmt=None, pmx=None, live2d_hint=None, language=None
):
    """构建 manifest 并返回打包需要的附带信息。

    :param src_dir: 素材目录（卡根，不要求 manifest.json）。
    :param meta: 用户填的 ``{"id","name","subtitle","author","view_hint"}``；
        另可带 ``format`` / ``pmx`` / ``live2d_hint`` / ``anim`` 以便从 API 传入。
    :param fmt: ``"auto"`` / ``"2"`` / ``"3"``；缺省取 ``meta["format"]``，再缺省 auto。
    :param pmx: PMX 路径（相对素材目录或绝对路径）；缺省取 ``meta["pmx"]`` 或自动扫描。
    :param live2d_hint: 写进 ``contents.live2dHint`` 的 dict；缺省取 ``meta["live2d_hint"]``。
    :param language: 显式声明 v3 的 ``manifest.language``（``ja`` / ``zh`` / ``other``）；
        缺省取 ``meta["language"]``，再缺省沿用源目录已有 manifest 的 ``language``，
        最后用 ``vits/meta.json`` 符号表推断的值。非法显式值抛 ``ValueError``。
    :return: ``{"manifest", "version", "extra_files", "pmx_plan", "prune_prefixes",
        "avatar_entry", "format", "language"}``。

    版本选择（PACKER_ALIGN_v3 D4）：

    * ``auto``：有 pmx / gltf / image 内容 → v3；只有 live2d 内容（或什么都没有）→ v2
      （现有 GUI / Live2D 路径继续写 v2）；
    * ``"3"`` / ``"2"``：强制。

    本函数不抛用户可见异常（非法 ``fmt`` 属于编程错误，抛 ``ValueError``）：
    ``vits/meta.json`` 读不到时省略 ``sampleRate``，由后续规则报 E3010/E3011/E5003。
    """
    root = Path(src_dir)
    meta = _dict(meta)
    fmt_value = resolve_format(fmt if fmt is not None else meta.get("format"))
    source_manifest = _source_manifest(root)
    if live2d_hint is None:
        candidate_hint = meta.get("live2d_hint")
        if isinstance(candidate_hint, dict):
            live2d_hint = candidate_hint
        elif isinstance(source_manifest, dict):
            source_contents = source_manifest.get("contents")
            if isinstance(source_contents, dict) and isinstance(
                source_contents.get("live2dHint"), dict
            ):
                # 重打包已解包的 v3 卡：沿用源 manifest 里的 live2dHint
                live2d_hint = source_contents["live2dHint"]
    meta_anim = meta.get("anim") if isinstance(meta.get("anim"), dict) else None

    pmx_spec = pmx if pmx is not None else meta.get("pmx")
    if not pmx_spec and meta_anim is not None:
        if _text(meta_anim.get("type")).strip().lower() == "pmx":
            pmx_spec = _text(meta_anim.get("model")) or None
    plan = pmxlayout.plan_pmx(str(root), pmx_spec)

    avatar_entry = find_avatar_entry(root)
    gltf_rel = None
    if root.is_dir() and not plan["found"] and not plan["requested"] and meta_anim is None:
        gltf_rel = pmxlayout.find_gltf(root)

    # -- 版本选择 ------------------------------------------------------------
    has_anim_content = bool(
        plan["found"] or plan["requested"] or meta_anim is not None or gltf_rel
        or _source_is_v3(source_manifest)
    )
    if fmt_value == constants.FORMAT_AUTO:
        version = (
            constants.WRITE_FORMAT_VERSION
            if has_anim_content
            else constants.V2_FORMAT_VERSION
        )
    else:
        version = int(fmt_value)

    # CardStudio 2.2：角色语言（仅 v3 写入；v2 保持旧结构不动）。
    # 显式值先校验（即使 v2 也拦住非法 API 参数）；源 manifest 里的非法值交给 E8104。
    explicit_language = language if language is not None else meta.get("language")
    if (
        explicit_language is not None
        and explicit_language != ""
        and not language_mod.is_language_value(explicit_language)
    ):
        raise ValueError("language 只能是 ja / zh / other，收到：%r" % (explicit_language,))
    voice_meta = read_voice_meta(root / constants.VOICE_DIR_DEFAULT / constants.VOICE_META_FILE)
    inferred_language = language_mod.detect_voice_language(voice_meta)
    resolved_language = _resolve_manifest_language(
        language, meta, source_manifest, inferred_language
    )

    dir_name = root.name or "card"
    card_id = _text(meta.get("id")).strip() or default_id_from_dir(dir_name)
    name = _text(meta.get("name")).strip() or dir_name
    subtitle = _text(meta.get("subtitle"))
    author = _text(meta.get("author"))

    contents = {}
    if version == constants.V2_FORMAT_VERSION and avatar_entry:
        contents["avatar"] = {
            "type": constants.AVATAR_TYPE_DEFAULT,
            "entry": avatar_entry,
            "viewHint": _write_view_hint(meta.get("view_hint")),
        }
    _voice_persona_lines(root, contents)

    # -- contents.anim --------------------------------------------------------
    anim = None
    if meta_anim is not None:
        anim = _sanitize_anim(meta_anim)
        if anim.get("type") == "pmx" and plan.get("model"):
            anim["model"] = plan["model"]
    elif plan["found"] or plan["requested"]:
        if plan.get("model"):
            anim = {"type": "pmx", "model": plan["model"]}
            motion = plan.get("motion") or {}
            if motion.get("motion"):
                anim["motion"] = motion["motion"]
            if motion.get("idle"):
                anim["idle"] = motion["idle"]
    elif gltf_rel:
        anim = {"type": "gltf", "model": gltf_rel}
    if anim:
        contents["anim"] = anim

    # -- contents.live2dHint（仅 v3） ------------------------------------------
    hint = _sanitize_hint(live2d_hint) if live2d_hint is not None else {}
    if version == constants.WRITE_FORMAT_VERSION and hint:
        contents["live2dHint"] = hint

    manifest_obj = {
        "format": constants.FORMAT_VALUE,
        "version": version,
        "id": card_id,
        "name": name,
        "subtitle": subtitle,
        "author": author,
        "createdAt": utc_now(),
    }
    if version == constants.WRITE_FORMAT_VERSION:
        manifest_obj["language"] = resolved_language
    manifest_obj["contents"] = contents

    # v3 不内嵌 Live2D：源目录里的 live2d 外观目录不复制进卡（用户自行导入 + 绑定）
    prune_prefixes = []
    if version == constants.WRITE_FORMAT_VERSION and avatar_entry:
        folder = avatar_entry.rsplit("/", 1)[0] if "/" in avatar_entry else ""
        if folder:
            prune_prefixes.append(folder + "/")
    # PMX 所在目录只在「v3」或「没有 live2d 外观」时整目录重排到 pmx/；
    # v2 + live2d 卡（现有 GUI 回退路径）保留原目录，只剔除被 pmx/ 消费的文件
    prune_dir = ""
    if version == constants.WRITE_FORMAT_VERSION or not avatar_entry:
        prune_dir = plan.get("prune_dir") or ""

    return {
        "manifest": manifest_obj,
        "version": version,
        "format": fmt_value,
        "extra_files": dict(plan.get("extra_files") or {}),
        "pmx_plan": plan,
        "prune_prefixes": prune_prefixes,
        "prune_dir": prune_dir,
        "avatar_entry": avatar_entry,
        "language": manifest_obj.get("language"),
    }


def build_manifest(src_dir, meta=None, **kwargs):
    """生成 manifest（向后兼容：``build_manifest(src_dir, meta)`` 仍然可用）。

    返回 :func:`build_manifest_info` 里的 ``manifest``；``fmt`` / ``pmx`` /
    ``live2d_hint`` 通过关键字参数或 ``meta`` 传入（见 :func:`build_manifest_info`）。
    """
    return build_manifest_info(src_dir, meta, **kwargs)["manifest"]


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
        # 归一化视图转回的是 v2 形态（avatar/voice/persona/lines），版本仍写 2
        "version": constants.V2_FORMAT_VERSION,
        "id": _text(normalized.get("id")) or _text(meta.get("id")),
        "name": _text(normalized.get("name")) or _text(meta.get("name")),
        "subtitle": _text(normalized.get("subtitle")),
        "author": _text(normalized.get("author")),
        "createdAt": _text(normalized.get("createdAt")) or utc_now(),
        "contents": out_contents,
    }
