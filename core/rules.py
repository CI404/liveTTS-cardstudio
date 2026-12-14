# -*- coding: utf-8 -*-
"""校验规则（SPEC §6.1 / §6.2 / §6.3 的 96 条 + 卡 v3 追加的 9 条 + 语言 4 条），每条一个函数。

（CardStudio 2.0 追加 9 条卡 v3 规则 E8001–E8006 / W8001–W8002 / I8001，见文件末尾
「卡 v3」一节；CardStudio 2.2 追加 4 条角色语言规则 E8101 / E8103 / E8104 / W8102，
只对 v3 卡生效；旧 96 条规则对 v1/v2 卡的行为保持不变。）

约定（SPEC §6.0 + 评审补充通则）：

1. 一个函数只负责**一个码**；命中返回 issue ``dict``，未命中返回 ``None``。
   同一码可能要报多条（例如 E1004 每个反斜杠条目一条）时返回 ``list``。
2. **一个缺陷只给一个码**：缺失（E30xx）优先于非法（E5xxx/E6xxx），
   非法优先于建议（W/I）。因此「路径本身不安全」的清单字段不再重复报
   E3003/E3012/E3013/E3008，交给 E6001–E6003。
3. 前置条件不成立（manifest 没读到、meta.json 不存在…）就**跳过并继续**，
   绝不抛异常；校验顺序见 validate.py 的 ``RULE_PHASES``。
4. 规则只读 :class:`RuleContext`，不做任何落盘操作。
"""

import json
import posixpath
import re
import struct
from dataclasses import dataclass, field

from . import constants
from . import language as language_mod
from .errors import issue

__all__ = [
    "RuleContext",
    "RefCheck",
    "RULE_PHASES",
    "RULE_FUNCTIONS",
    "RULES_BY_CODE",
    "ALL_RULE_CODES",
    "run_rule",
]


# ---------------------------------------------------------------------------
# 上下文
# ---------------------------------------------------------------------------


@dataclass
class RuleContext:
    """一次校验过程里所有规则共享的只读事实。"""

    mode: str = "lcard"  # 'lcard' | 'dir'
    input_path: str = ""
    source: object = None  # container.CardSource
    container: object = None  # container.ContainerInfo
    container_error: str = ""
    manifest_location: object = None  # container.ManifestLocation
    manifest_bytes: object = None
    manifest: object = None
    manifest_parse_error: str = ""
    manifest_read_error: str = ""
    normalized: object = None
    existing_ids: object = None
    #: 是否校验 id/name。素材目录模式在「没有用户输入」时跳过（目录名只是占位），
    #: pack() 内部强制为 True，保证非法 id 一定打不出来。
    identity_required: bool = True
    _cache: dict = field(default_factory=dict)

    # -- 派生属性 -----------------------------------------------------------

    def manifest_pathname(self):
        """manifest.json 在包内的路径（用于 issue.path）。"""
        location = self.manifest_location
        if location is not None and getattr(location, "rel_path", ""):
            return location.rel_path
        return constants.MANIFEST_PATH

    def has_container(self):
        return self.mode == "lcard" and bool(self.container) and not self.container_error


# ---------------------------------------------------------------------------
# 通用读取辅助（带缓存，绝不对调用方抛异常）
# ---------------------------------------------------------------------------


def _norm(ctx):
    return ctx.normalized if isinstance(ctx.normalized, dict) else None


def _n_contents(ctx):
    normalized = _norm(ctx)
    if not normalized:
        return None
    contents = normalized.get("contents")
    return contents if isinstance(contents, dict) else None


def _avatar(ctx):
    contents = _n_contents(ctx)
    if not contents:
        return {"present": False, "type": "", "entry": "", "viewHint": ""}
    return contents.get("avatar") or {"present": False, "type": "", "entry": "", "viewHint": ""}


def _voice(ctx):
    contents = _n_contents(ctx)
    if not contents:
        return {"present": False, "dir": "", "sampleRate": 0}
    return contents.get("voice") or {"present": False, "dir": "", "sampleRate": 0}


def _persona(ctx):
    contents = _n_contents(ctx)
    return contents.get("persona") if contents else None


def _lines(ctx):
    contents = _n_contents(ctx)
    return contents.get("lines") if contents else None


def _anim(ctx):
    contents = _n_contents(ctx)
    default = {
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
    if not contents:
        return default
    return contents.get("anim") or default


def _hint(ctx):
    contents = _n_contents(ctx)
    default = {
        "present": False,
        "names": [],
        "motionGroups": [],
        "paramSig": "",
        "textureCount": 0,
        "preferredModelId": "",
        "params": [],
        "paramSource": "",
    }
    if not contents:
        return default
    return contents.get("live2dHint") or default


def _source_version(ctx):
    normalized = _norm(ctx)
    if not normalized:
        return None
    value = normalized.get("source_version")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _is_v3(ctx):
    version = _source_version(ctx)
    return version is not None and version >= constants.WRITE_FORMAT_VERSION


def _voice_dir(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return ""
    value = voice.get("dir")
    return value if isinstance(value, str) else ""


def _raw_contents(ctx):
    raw = ctx.manifest if isinstance(ctx.manifest, dict) else None
    if not raw:
        return None
    contents = raw.get("contents")
    return contents if isinstance(contents, dict) else None


def _entry_actual(ctx, rel_path):
    """返回包内实际条目名（精确优先，其次仅大小写不同）；不存在返回 ``None``。"""
    if ctx.source is None or not isinstance(rel_path, str) or not rel_path:
        return None
    return ctx.source.find_any(rel_path)


def _entry_exists(ctx, rel_path):
    return _entry_actual(ctx, rel_path) is not None


def _read(ctx, rel_path):
    if ctx.source is None or not isinstance(rel_path, str):
        return None
    return ctx.source.read(rel_path)


def _read_text(ctx, rel_path):
    data = _read(ctx, rel_path)
    if data is None:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        return None


def _read_json(ctx, rel_path):
    """读并解析 JSON，返回 ``(obj, error)``；失败时 ``obj`` 为 ``None``。"""
    data = _read(ctx, rel_path)
    if data is None:
        return None, "读取失败（条目不存在、损坏或被加密）"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        return None, "不是 UTF-8 文本（%s）" % exc
    try:
        return json.loads(text), ""
    except ValueError as exc:
        return None, str(exc)


def _fmt(value):
    """把任意值转成可读文案片段。"""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _declared_path_unusable(value):
    """清单路径是否「本身就不安全/不可用」（由 E6001–E6005 负责报）。

    这类字段不再重复报「文件不存在」（E3003/E3012/E3013/E3008），
    落实 SPEC §6.0「一个缺陷只给一个码」。
    """
    if not isinstance(value, str) or not value:
        return True
    if "\\" in value:
        return True
    if value.startswith("/") or value.startswith("//"):
        return True
    if re.match(constants.DRIVE_PREFIX_PATTERN, value):
        return True
    if ".." in value.split("/"):
        return True
    if value.endswith("/"):
        return True
    if re.search(constants.ILLEGAL_PATH_CHARS_PATTERN, value):
        return True
    return False


def _manifest_paths(ctx):
    """清单里所有非空路径字段：``[(field, value, is_dir_field)]``。"""
    paths = []
    avatar = _avatar(ctx)
    if avatar.get("present") and isinstance(avatar.get("entry"), str) and avatar["entry"]:
        paths.append(("contents.avatar.entry", avatar["entry"], False))
    voice = _voice(ctx)
    if voice.get("present") and isinstance(voice.get("dir"), str) and voice["dir"]:
        paths.append(("contents.voice.dir", voice["dir"], True))
    persona = _persona(ctx)
    if persona:
        paths.append(("contents.persona", persona, False))
    lines = _lines(ctx)
    if lines:
        paths.append(("contents.lines", lines, False))
    anim = _anim(ctx)
    if anim.get("present") and anim.get("type") in constants.ANIM_TYPES:
        for key in constants.ANIM_PATH_FIELDS:
            value = anim.get(key)
            if isinstance(value, str) and value:
                paths.append(("contents.anim." + key, value, False))
    return paths


# -- meta.json 缓存 ---------------------------------------------------------


def _voice_dir_actual(ctx):
    """语音目录在包内的实际名字（精确或大小写近似）；不存在返回 ``None``。"""
    directory = _voice_dir(ctx)
    if not directory or ctx.source is None:
        return None
    if ctx.source.has_dir(directory):
        return directory
    return ctx.source.find_ci_dir(directory)


def _meta_cached(ctx):
    key = "meta"
    if key in ctx._cache:
        return ctx._cache[key]
    result = (None, "", None, "")
    directory = _voice_dir_actual(ctx)
    if directory:
        rel_path = directory + "/" + constants.VOICE_META_FILE
        actual = _entry_actual(ctx, rel_path)
        if actual and ctx.source.has_file(actual):
            data = _read(ctx, actual)
            obj, error = (None, "")
            if data is None:
                error = "读取失败（条目不存在、损坏或被加密）"
            else:
                try:
                    obj = json.loads(data.decode("utf-8-sig"))
                except UnicodeError as exc:
                    error = "不是 UTF-8 文本（%s）" % exc
                except ValueError as exc:
                    error = str(exc)
                if obj is not None and not isinstance(obj, dict):
                    obj, error = None, "顶层不是 JSON 对象"
            result = (obj, error, directory, actual)
    ctx._cache[key] = result
    return result


def _meta(ctx):
    obj, error, _directory, _path = _meta_cached(ctx)
    return obj, error


def _sample_rate(ctx):
    """meta.sample_rate 的合法值（正整数）；非法/缺失返回 ``None``。"""
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    value = meta.get("sample_rate")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value > 0 and float(value).is_integer():
        return int(value)
    return None


# -- lines.json 缓存 --------------------------------------------------------


def _mirror_lines_path(ctx):
    directory = _voice_dir(ctx)
    if not directory:
        return None
    return directory.rstrip("/") + "/" + constants.VOICE_LINES_FILE


def _lines_cached(ctx):
    key = "lines"
    if key in ctx._cache:
        return ctx._cache[key]
    path = None
    mirror = _mirror_lines_path(ctx)
    if mirror and _voice_dir_actual(ctx):
        candidate = _entry_actual(ctx, mirror)
        if candidate and ctx.source.has_file(candidate):
            path = candidate
    if path is None:
        declared = _lines(ctx)
        if declared and not _declared_path_unusable(declared):
            candidate = _entry_actual(ctx, declared)
            if candidate and ctx.source.has_file(candidate):
                path = candidate
    items, error = None, ""
    if path:
        data = _read(ctx, path)
        if data is None:
            error = "读取失败（条目不存在、损坏或被加密）"
        else:
            try:
                obj = json.loads(data.decode("utf-8-sig"))
            except UnicodeError as exc:
                obj, error = None, "不是 UTF-8 文本（%s）" % exc
            except ValueError as exc:
                obj, error = None, str(exc)
            if obj is not None:
                if isinstance(obj, dict) and isinstance(obj.get("lines"), list):
                    items = obj["lines"]
                else:
                    error = "缺少 lines 数组"
    ctx._cache[key] = (items, error, path)
    return ctx._cache[key]


# -- model3.json 与引用 -----------------------------------------------------


def _model3_cached(ctx):
    key = "model3"
    if key in ctx._cache:
        return ctx._cache[key]
    avatar = _avatar(ctx)
    path, doc, error = None, None, ""
    entry = avatar.get("entry")
    if (
        avatar.get("present")
        and avatar.get("type") == constants.AVATAR_TYPE_DEFAULT
        and isinstance(entry, str)
        and entry
        and entry.lower().endswith(constants.MODEL3_SUFFIX)
        and not _declared_path_unusable(entry)
    ):
        actual = _entry_actual(ctx, entry)
        if actual and ctx.source.has_file(actual):
            path = actual
            obj, parse_error = _read_json(ctx, actual)
            if obj is None:
                error = parse_error
            elif isinstance(obj, dict):
                doc = obj
            else:
                error = "顶层不是 JSON 对象"
    ctx._cache[key] = (path, doc, error)
    return ctx._cache[key]


def _is_absolute_ref(value):
    if value.startswith("/") or value.startswith("\\") or value.startswith("//"):
        return True
    if re.match(constants.DRIVE_PREFIX_PATTERN, value):
        return True
    if re.match(constants.URL_SCHEME_PATTERN, value):
        return True
    return False


@dataclass
class RefCheck:
    """model3.json 里的一条资源引用及其解析结果。"""

    kind: str  # moc / texture / single / expression / motion / sound
    key: str  # FileReferences 里的字段名，例如 Moc / Textures[0] / Motions.Idle[0].File
    ref: str  # model3 里写的原始字符串
    resolved: str  # posixpath.normpath(dirname(entry) + "/" + ref)
    status: str = "ok"  # ok / zero / case / missing / abs / traversal
    actual: str = ""


def _classify_ref(ctx, check):
    value = check.ref
    if _is_absolute_ref(value):
        return "abs", ""
    if "\\" in value or ".." in value.split("/"):
        return "traversal", ""
    resolved = check.resolved
    if resolved == ".." or resolved.startswith("../"):
        return "traversal", ""
    if ctx.source is not None and ctx.source.has_file(resolved):
        if check.kind in ("moc", "texture") and ctx.source.size(resolved) == 0:
            return "zero", resolved
        return "ok", resolved
    if ctx.source is not None:
        actual = ctx.source.find_ci_file(resolved)
        if actual:
            return "case", actual
    return "missing", ""


def _refs_cached(ctx):
    key = "refs"
    if key in ctx._cache:
        return ctx._cache[key]
    path, doc, _error = _model3_cached(ctx)
    refs = []
    if doc and path:
        file_references = doc.get("FileReferences")
        if isinstance(file_references, dict):
            base = posixpath.dirname(path)

            def add(kind, field_name, ref):
                resolved = posixpath.normpath(posixpath.join(base, ref)) if base else posixpath.normpath(ref)
                refs.append(RefCheck(kind=kind, key=field_name, ref=ref, resolved=resolved))

            moc = file_references.get("Moc")
            if isinstance(moc, str) and moc:
                add("moc", "Moc", moc)
            for single in ("Physics", "Pose", "UserData", "DisplayInfo"):
                value = file_references.get(single)
                if isinstance(value, str) and value:
                    add("single", single, value)
            textures = file_references.get("Textures")
            if isinstance(textures, list):
                for index, value in enumerate(textures):
                    if isinstance(value, str) and value:
                        add("texture", "Textures[%d]" % index, value)
            expressions = file_references.get("Expressions")
            if isinstance(expressions, list):
                for index, item in enumerate(expressions):
                    if isinstance(item, dict) and isinstance(item.get("File"), str) and item["File"]:
                        add("expression", "Expressions[%d].File" % index, item["File"])
            motions = file_references.get("Motions")
            if isinstance(motions, dict):
                for group, items in motions.items():
                    if not isinstance(items, list):
                        continue
                    for index, item in enumerate(items):
                        if not isinstance(item, dict):
                            continue
                        motion_file = item.get("File")
                        if isinstance(motion_file, str) and motion_file:
                            add("motion", "Motions.%s[%d].File" % (group, index), motion_file)
                        sound = item.get("Sound")
                        if isinstance(sound, str) and sound:
                            add("sound", "Motions.%s[%d].Sound" % (group, index), sound)

    for check in refs:
        check.status, check.actual = _classify_ref(ctx, check)

    ctx._cache[key] = refs
    return refs


# ---------------------------------------------------------------------------
# 一、容器 / zip（E1001、E1004–E1011、W1001–W1005、I1001–I1003）
# ---------------------------------------------------------------------------


def check_E1001(ctx):
    if ctx.mode != "lcard" or not ctx.container_error:
        return None
    return issue("E1001", detail=ctx.container_error)


def check_E1004(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        if "\\" in entry.orig_name:
            results.append(issue("E1004", path=entry.orig_name, name=entry.orig_name))
    return results


def check_E1006(ctx):
    if not ctx.has_container():
        return None
    seen = {}
    for entry in ctx.container.entries:
        seen[entry.name] = seen.get(entry.name, 0) + 1
    results = []
    for name in sorted(seen):
        if seen[name] > 1:
            results.append(issue("E1006", path=name, name=name))
    return results


def check_E1007(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        name = entry.orig_name.replace("\\", "/")
        if name.startswith("/") or re.match(constants.DRIVE_PREFIX_PATTERN, name):
            results.append(issue("E1007", path=entry.orig_name, name=entry.orig_name))
    return results


def check_E1008(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        name = entry.orig_name.replace("\\", "/")
        if ".." in name.split("/"):
            results.append(issue("E1008", path=entry.orig_name, name=entry.orig_name))
    return results


def check_E1009(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        if entry.flag_bits & 0x0001:
            results.append(issue("E1009", path=entry.name))
    return results


def check_E1010(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        if entry.method not in constants.ZIP_ALLOWED_METHODS:
            results.append(issue("E1010", path=entry.name, method=entry.method))
    return results


def check_E1011(ctx):
    if not ctx.has_container():
        return None
    info = ctx.container
    if not info.entries:
        return issue("E1011", path=constants.MANIFEST_PATH)
    location = ctx.manifest_location
    if location is not None and location.kind in ("root", "wrapped"):
        for entry in info.entries:
            if entry.name == location.rel_path and entry.file_size == 0:
                return issue("E1011", path=location.rel_path)
    return None


def check_W1001(ctx):
    if not ctx.has_container():
        return None
    total = ctx.container.total_uncompressed
    limit = constants.LIMITS["warn_uncompressed_bytes"]
    if total > limit:
        return issue("W1001", mb="%.1f" % (total / (1024.0 * 1024.0)))
    return None


def check_W1002(ctx):
    if not ctx.has_container():
        return None
    count = len(ctx.container.file_entries)
    if count > constants.LIMITS["warn_file_count"]:
        return issue("W1002", count=count)
    return None


def check_W1003(ctx):
    """非 ASCII 条目名：v2 Live2D 卡与其它形态仍警告；v3 PMX/glTF/image 卡放行。

    HANDOFF §1 明确允许中文名，PMX/glTF 的资源引用写在文件内部（自带编码），
    条目名只要与引用逐字节一致即可，不再属于「未验证风险」。
    """
    if not ctx.has_container():
        return None
    if _is_v3(ctx) and _anim(ctx).get("type") in constants.ANIM_TYPES:
        return None
    results = []
    for entry in ctx.container.entries:
        if not entry.name.isascii():
            results.append(issue("W1003", path=entry.name, name=entry.name))
    return results


def check_W1004(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        if entry.is_dir:
            results.append(issue("W1004", path=entry.name, name=entry.name))
    return results


def _is_junk_name(name):
    base = name.rsplit("/", 1)[-1]
    if base in constants.JUNK_FILE_NAMES:
        return True
    for prefix in constants.JUNK_DIR_PREFIXES:
        if name.startswith(prefix) or ("/" + prefix) in name:
            return True
    return False


def check_W1005(ctx):
    if not ctx.has_container():
        return None
    results = []
    for entry in ctx.container.entries:
        if _is_junk_name(entry.name):
            results.append(issue("W1005", path=entry.name, name=entry.name))
    return results


def check_I1001(ctx):
    if not ctx.has_container():
        return None
    for entry in ctx.container.entries:
        if entry.method == constants.ZIP_METHOD_STORE and not entry.is_dir:
            return issue("I1001", path=entry.name)
    return None


def check_I1002(ctx):
    if not ctx.has_container():
        return None
    location = ctx.manifest_location
    if location is None or location.kind not in ("root", "wrapped"):
        return None
    entries = [entry for entry in ctx.container.entries]
    if entries and entries[0].name != location.rel_path:
        return issue("I1002", path=location.rel_path)
    return None


def check_I1003(ctx):
    if not ctx.has_container():
        return None
    if ctx.container.comment:
        return issue("I1003", path=constants.MANIFEST_PATH)
    return None


# ---------------------------------------------------------------------------
# 二、manifest 定位（E1002、E1003、W1006）
# ---------------------------------------------------------------------------


def check_E1002(ctx):
    if ctx.mode != "lcard" or ctx.container_error:
        return None
    location = ctx.manifest_location
    if location is not None and location.kind == "missing":
        return issue("E1002")
    return None


def check_E1003(ctx):
    if ctx.mode != "lcard" or ctx.container_error:
        return None
    location = ctx.manifest_location
    if location is not None and location.kind == "deep":
        return issue("E1003", path=location.rel_path, depth=location.depth)
    return None


def check_W1006(ctx):
    if ctx.mode != "lcard" or ctx.container_error:
        return None
    location = ctx.manifest_location
    if location is not None and location.kind == "wrapped":
        return issue("W1006", path=location.prefix, name=location.rel_path)
    return None


# ---------------------------------------------------------------------------
# 三、manifest 读取（E1005、E2001）
# ---------------------------------------------------------------------------


def check_E1005(ctx):
    if ctx.mode != "lcard":
        return None
    data = ctx.manifest_bytes
    if not isinstance(data, (bytes, bytearray)):
        return None
    if bytes(data[:3]) == b"\xef\xbb\xbf":
        return issue("E1005", path=ctx.manifest_pathname())
    return None


def check_E2001(ctx):
    if ctx.mode != "lcard" or ctx.container_error:
        return None
    if not ctx.manifest_parse_error:
        return None
    return issue("E2001", path=ctx.manifest_pathname(), detail=ctx.manifest_parse_error)


# ---------------------------------------------------------------------------
# 四、format / version / id / name / contents（E2002–E2009、I2001–I2003）
# ---------------------------------------------------------------------------


def _manifest_dict(ctx):
    return ctx.manifest if isinstance(ctx.manifest, dict) else None


def check_E2002(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("format", None)
    if isinstance(value, str) and value == constants.FORMAT_VALUE:
        return None
    return issue("E2002", path=ctx.manifest_pathname(), value=_fmt(value) if value is not None else "(缺失)")


def check_E2003(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("version")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return issue("E2003", path=ctx.manifest_pathname(), value=_fmt(value))
    return None


def check_E2004(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("version")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value > constants.WRITE_FORMAT_VERSION:
        return issue("E2004", path=ctx.manifest_pathname(), value=value)
    return None


def check_E2005(ctx):
    if not ctx.identity_required:
        return None
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("id")
    if isinstance(value, str) and value.strip():
        return None
    return issue("E2005", path=ctx.manifest_pathname())


def check_E2006(ctx):
    if not ctx.identity_required:
        return None
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("id")
    if not isinstance(value, str) or not value.strip():
        return None
    if re.fullmatch(constants.ID_PATTERN, value):
        return None
    return issue("E2006", path=ctx.manifest_pathname(), id=value)


def check_E2007(ctx):
    if not ctx.identity_required:
        return None
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("id")
    if isinstance(value, str) and value in constants.RESERVED_IDS:
        return issue("E2007", path=ctx.manifest_pathname(), id=value)
    return None


def check_E2008(ctx):
    if not ctx.identity_required:
        return None
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    value = manifest.get("name")
    if isinstance(value, str) and value.strip():
        return None
    return issue("E2008", path=ctx.manifest_pathname())


def check_E2009(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    contents = manifest.get("contents")
    if isinstance(contents, dict):
        return None
    return issue("E2009", path=ctx.manifest_pathname())


def check_I2001(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None or not ctx.existing_ids:
        return None
    value = manifest.get("id")
    if isinstance(value, str) and value in ctx.existing_ids:
        return issue("I2001", path=ctx.manifest_pathname(), id=value)
    return None


def check_I2002(ctx):
    contents = _raw_contents(ctx)
    if contents is None:
        return None
    results = []
    for key in contents:
        if key not in constants.CONTENTS_KNOWN_KEYS:
            results.append(issue("I2002", path=ctx.manifest_pathname(), key=key))
    return results


def check_I2003(ctx):
    normalized = _norm(ctx)
    if not normalized:
        return None
    if normalized.get("source_version") == 1:
        return issue("I2003", path=ctx.manifest_pathname())
    return None


# ---------------------------------------------------------------------------
# 五、清单路径安全（E6001–E6006，SPEC §6 未列入 §6.4 顺序，实现插在归一化之后）
# ---------------------------------------------------------------------------


def check_E6001(ctx):
    results = []
    for field_name, value, _is_dir in _manifest_paths(ctx):
        if "\\" in value:
            results.append(issue("E6001", path=value, field=field_name))
    return results


def check_E6002(ctx):
    results = []
    for field_name, value, _is_dir in _manifest_paths(ctx):
        if value.startswith("/") or value.startswith("//") or re.match(constants.DRIVE_PREFIX_PATTERN, value):
            results.append(issue("E6002", path=value, field=field_name))
    return results


def check_E6003(ctx):
    results = []
    for field_name, value, _is_dir in _manifest_paths(ctx):
        if ".." in value.split("/"):
            results.append(issue("E6003", path=value, field=field_name))
    return results


def check_E6004(ctx):
    """空路径交给 E3002/E3007/E3013；这里只报「以 / 结尾」的目录式路径。

    ``contents.voice.dir`` 本来就应当指向目录，不参与本规则。
    """
    results = []
    for field_name, value, is_dir in _manifest_paths(ctx):
        if is_dir:
            continue
        if value.endswith("/"):
            results.append(issue("E6004", path=value, field=field_name))
    return results


def check_E6005(ctx):
    results = []
    for field_name, value, _is_dir in _manifest_paths(ctx):
        if value.startswith("/") or re.match(constants.DRIVE_PREFIX_PATTERN, value):
            continue  # 绝对路径已由 E6002 报告
        if re.search(constants.ILLEGAL_PATH_CHARS_PATTERN, value):
            results.append(issue("E6005", path=value, field=field_name))
    return results


def check_E6006(ctx):
    if ctx.source is None:
        return None
    results = []
    for field_name, value, is_dir in _manifest_paths(ctx):
        if _declared_path_unusable(value):
            continue
        if is_dir:
            if ctx.source.has_dir(value):
                continue
            actual = ctx.source.find_ci_dir(value)
        else:
            if ctx.source.has_file(value):
                continue
            actual = ctx.source.find_ci_file(value)
        if actual:
            results.append(issue("E6006", path=value, field=field_name, actual=actual))
    return results


# ---------------------------------------------------------------------------
# 六、内容块与外观（E3001–E3005、E3015、E4001–E4012、W4001、W4002、I4001、I4002）
# ---------------------------------------------------------------------------


def _is_empty_card(ctx):
    """SPEC §6.1 E3001：contents 不含任何已知块。

    已知块：voice/vits/avatar/live2d/persona/lines；卡 v3 追加 anim / live2dHint。

    ``contents`` 整个缺失时由 E2009 负责，不算「空卡」。
    """
    if _raw_contents(ctx) is None:
        return False
    contents = _n_contents(ctx)
    if not contents:
        return False
    return not (
        contents["avatar"].get("present")
        or contents["voice"].get("present")
        or contents.get("persona")
        or contents.get("lines")
        or _anim(ctx).get("present")
        or _hint(ctx).get("present")
    )


def check_E3001(ctx):
    if not _is_empty_card(ctx):
        return None
    return issue("E3001", path=ctx.manifest_pathname())


def check_E3002(ctx):
    avatar = _avatar(ctx)
    if not avatar.get("present"):
        return None
    entry = avatar.get("entry")
    if isinstance(entry, str) and entry.strip():
        return None
    return issue("E3002", path=ctx.manifest_pathname())


def check_E3003(ctx):
    avatar = _avatar(ctx)
    if not avatar.get("present"):
        return None
    entry = avatar.get("entry")
    if not isinstance(entry, str) or not entry.strip():
        return None
    if _declared_path_unusable(entry):
        return None  # E6001–E6005 已经报过
    actual = _entry_actual(ctx, entry)
    if actual and ctx.source.has_file(actual):
        return None
    return issue("E3003", path=entry, entry=entry)


def check_E3004(ctx):
    avatar = _avatar(ctx)
    if not avatar.get("present"):
        return None
    avatar_type = avatar.get("type")
    if avatar_type in constants.AVATAR_TYPES_KNOWN:
        return None
    return issue("E3004", path=ctx.manifest_pathname(), type=_fmt(avatar_type))


def check_E3005(ctx):
    avatar = _avatar(ctx)
    if not avatar.get("present"):
        return None
    avatar_type = avatar.get("type")
    if avatar_type not in constants.AVATAR_TYPES_KNOWN:
        return None
    if avatar_type in constants.AVATAR_TYPES_SUPPORTED:
        return None
    return issue("E3005", path=ctx.manifest_pathname(), type=avatar_type)


def check_E3015(ctx):
    avatar = _avatar(ctx)
    if not avatar.get("present"):
        return None
    if avatar.get("type") != constants.AVATAR_TYPE_DEFAULT:
        return None
    entry = avatar.get("entry")
    if not isinstance(entry, str) or not entry.strip():
        return None
    if _declared_path_unusable(entry):
        return None  # E6001–E6005 已经报过
    if entry.lower().endswith(constants.MODEL3_SUFFIX):
        return None
    return issue("E3015", path=entry, entry=entry)


def check_E4001(ctx):
    path, doc, error = _model3_cached(ctx)
    if doc is not None:
        return None
    avatar = _avatar(ctx)
    entry = avatar.get("entry")
    if not isinstance(entry, str) or not entry.strip() or _declared_path_unusable(entry):
        return None
    if not _entry_exists(ctx, entry):
        return None  # E3003 已经报过
    if not error:
        return None
    return issue("E4001", path=path or entry, entry=entry, detail=error)


def check_E4002(ctx):
    _path, doc, _error = _model3_cached(ctx)
    if doc is None:
        return None
    if isinstance(doc.get("FileReferences"), dict):
        return None
    avatar = _avatar(ctx)
    return issue("E4002", path=_avatar_entry_path(ctx), entry=avatar.get("entry") or "")


def _avatar_entry_path(ctx):
    avatar = _avatar(ctx)
    entry = avatar.get("entry")
    if isinstance(entry, str) and entry:
        actual = _entry_actual(ctx, entry)
        return actual or entry
    return ""


def _refs_by_status(ctx, kind=None, status=None):
    results = []
    for check in _refs_cached(ctx):
        if kind is not None and check.kind != kind:
            continue
        if status is not None and check.status != status:
            continue
        results.append(check)
    return results


def check_E4003(ctx):
    entry_path = _avatar_entry_path(ctx)
    return [
        issue("E4003", path=check.resolved, entry=entry_path)
        for check in _refs_by_status(ctx, kind="moc", status="missing")
    ]


def check_E4004(ctx):
    return [
        issue("E4004", path=check.resolved)
        for check in _refs_by_status(ctx, kind="texture", status="missing")
    ]


def check_E4005(ctx):
    return [
        issue("E4005", path=check.resolved, key=check.key)
        for check in _refs_by_status(ctx, kind="single", status="missing")
    ]


def check_E4006(ctx):
    return [
        issue("E4006", path=check.resolved)
        for check in _refs_by_status(ctx, kind="expression", status="missing")
    ]


def check_E4007(ctx):
    return [
        issue("E4007", path=check.resolved)
        for check in _refs_by_status(ctx, kind="motion", status="missing")
    ]


def check_E4008(ctx):
    return [
        issue("E4008", path=check.resolved)
        for check in _refs_by_status(ctx, kind="sound", status="missing")
    ]


def check_E4009(ctx):
    return [
        issue("E4009", path=check.actual or check.resolved)
        for check in _refs_by_status(ctx, status="zero")
        if check.kind in ("moc", "texture")
    ]


def check_E4010(ctx):
    return [issue("E4010", path=check.ref, ref=check.ref) for check in _refs_by_status(ctx, status="abs")]


def check_E4011(ctx):
    return [
        issue("E4011", path=check.ref, ref=check.ref)
        for check in _refs_by_status(ctx, status="traversal")
    ]


def check_E4012(ctx):
    return [
        issue("E4012", path=check.ref, ref=check.ref, actual=check.actual)
        for check in _refs_by_status(ctx, status="case")
    ]


def check_W4001(ctx):
    path, doc, _error = _model3_cached(ctx)
    if doc is None:
        return None
    if doc.get("Version") == constants.MODEL3_REQUIRED_VERSION:
        return None
    return issue("W4001", path=path or _avatar_entry_path(ctx))


def check_W4002(ctx):
    results = []
    for check in _refs_by_status(ctx, kind="moc"):
        if check.status != "ok":
            continue
        data = _read(ctx, check.actual)
        if not data:
            continue
        if bytes(data[:4]) != constants.MOC3_MAGIC:
            results.append(issue("W4002", path=check.actual))
    return results


def check_I4001(ctx):
    path, doc, _error = _model3_cached(ctx)
    if doc is None or not path or ctx.source is None:
        return None
    if not isinstance(doc.get("FileReferences"), dict):
        return None  # E4002 已经报过；此时逐个文件报「未引用」只会刷屏
    base = posixpath.dirname(path)
    prefix = base + "/" if base else ""
    referenced = {path}
    for check in _refs_cached(ctx):
        if check.status in ("ok", "case", "zero"):
            referenced.add(check.actual or check.resolved)
    results = []
    for name in ctx.source.files():
        if not name.startswith(prefix):
            continue
        if name in referenced:
            continue
        results.append(issue("I4001", path=name))
    return results


def check_I4002(ctx):
    count = len(_refs_by_status(ctx, kind="texture"))
    if count > constants.TEXTURE_MAX_RECOMMENDED:
        return issue("I4002", count=count)
    return None


# ---------------------------------------------------------------------------
# 七、语音目录与 meta（E3006–E3011、E5001–E5004、W3006–W3009、W5001、I5001、I5002）
# ---------------------------------------------------------------------------


def check_E3006(ctx):
    if _is_v3(ctx):
        return None  # 卡 v3：语音是可选块（HANDOFF §12.2）
    contents = _n_contents(ctx)
    if not contents or _raw_contents(ctx) is None:
        return None
    if contents["voice"].get("present"):
        return None
    if _is_empty_card(ctx):
        return None  # 空卡只报 E3001（SPEC §6.1 E3001 判定条件）
    return issue("E3006", path=ctx.manifest_pathname())


def check_E3007(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return None
    directory = voice.get("dir")
    if isinstance(directory, str) and directory.strip():
        return None
    return issue("E3007", path=ctx.manifest_pathname())


def check_E3008(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return None
    directory = voice.get("dir")
    if not isinstance(directory, str) or not directory.strip():
        return None
    if _declared_path_unusable(directory):
        return None  # E6001–E6003 已经报过
    if ctx.source is None:
        return None
    if ctx.source.has_dir(directory) or ctx.source.find_ci_dir(directory):
        return None
    return issue("E3008", path=directory, dir=directory)


def _voice_three_files(ctx):
    """返回 ``[(包内路径, 是否缺失)]``，只在语音目录存在时可用。"""
    directory = _voice_dir_actual(ctx)
    if not directory or ctx.source is None:
        return []
    results = []
    for filename in constants.VOICE_REQUIRED_FILES:
        rel_path = directory + "/" + filename
        actual = _entry_actual(ctx, rel_path)
        missing = actual is None or not ctx.source.has_file(actual)
        results.append((rel_path, missing))
    return results


def check_E3009(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return None
    if not _voice_dir_actual(ctx):
        return None  # E3008 已经报过「目录不存在」
    results = []
    for rel_path, missing in _voice_three_files(ctx):
        if not missing:
            continue
        item = issue("E3009", path=rel_path)
        if rel_path.endswith("/" + constants.VOICE_META_FILE):
            # SPEC §6.1 E3009：meta.json 用「缺少语音模型元信息」这一种文案
            item["message"] = "缺少语音模型元信息：%s" % rel_path
        results.append(item)
    return results


def check_E5001(ctx):
    if not _voice_dir_actual(ctx):
        return None
    results = []
    for rel_path, missing in _voice_three_files(ctx):
        if missing or not rel_path.endswith(".ms"):
            continue
        actual = _entry_actual(ctx, rel_path)
        if actual and ctx.source.size(actual) == 0:
            results.append(issue("E5001", path=rel_path))
    return results


def check_E3010(ctx):
    _meta_obj, error = _meta(ctx)
    _directory = _voice_dir_actual(ctx)
    if not _directory:
        return None
    _obj, _error, _dir, meta_path = _meta_cached(ctx)
    if not meta_path:
        return None  # E3009 已经报过缺失
    if not error:
        return None
    return issue("E3010", path=meta_path, detail=error)


def check_E3011(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    results = []
    for field_name in constants.META_REQUIRED_FIELDS:
        if field_name not in meta:
            results.append(
                issue("E3011", path=_meta_rel_path(ctx), field=field_name)
            )
    return results


def _meta_rel_path(ctx):
    directory = _voice_dir_actual(ctx) or _voice_dir(ctx)
    if not directory:
        return constants.VOICE_META_FILE
    return directory + "/" + constants.VOICE_META_FILE


def check_E5002(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    if "symbols" not in meta:
        return None  # E3011 报「缺失」
    symbols = meta.get("symbols")
    if isinstance(symbols, list) and symbols:
        return None
    return issue("E5002", path=_meta_rel_path(ctx))


def _is_positive_int(value):
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def check_E5003(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    if "sample_rate" not in meta:
        return None  # E3011 报「缺失」
    value = meta.get("sample_rate")
    if _is_positive_int(value):
        return None
    return issue("E5003", path=_meta_rel_path(ctx), value=_fmt(value))


def check_E5004(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    results = []
    for field_name in (constants.META_MODEL_TEXT2DUR, constants.META_MODEL_MEL2WAV):
        if field_name not in meta:
            continue  # E3011 报「缺失」
        value = meta.get(field_name)
        if isinstance(value, str) and value.strip():
            continue
        results.append(issue("E5004", path=_meta_rel_path(ctx), field=field_name))
    return results


def check_W3006(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return None
    declared = voice.get("sampleRate")
    if not isinstance(declared, (int, float)) or isinstance(declared, bool) or declared <= 0:
        return None
    actual = _sample_rate(ctx)
    if actual is None:
        return None
    if declared == actual:
        return None
    return issue(
        "W3006",
        path=ctx.manifest_pathname(),
        declared=_fmt(declared),
        actual=_fmt(actual),
    )


def check_W3007(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    directory = _voice_dir_actual(ctx)
    if not directory:
        return None
    results = []
    for field_name, default_rel in constants.G2P_DEFAULT_FILES.items():
        declared = meta.get(field_name)
        rel = declared.strip() if isinstance(declared, str) and declared.strip() else default_rel
        if _declared_path_unusable(rel):
            continue
        rel_path = posixpath.normpath(posixpath.join(directory, rel))
        actual = _entry_actual(ctx, rel_path)
        if actual and ctx.source.has_file(actual):
            continue
        results.append(issue("W3007", path=rel_path))
    return results


def check_W3008(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    symbols = meta.get("symbols")
    if not isinstance(symbols, list) or not symbols:
        return None
    if symbols[0] == "_":
        return None
    return issue("W3008", path=_meta_rel_path(ctx))


def check_W3009(ctx):
    meta, _error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    speakers = meta.get("speakers")
    if isinstance(speakers, list) and speakers:
        return None
    return issue("W3009", path=_meta_rel_path(ctx))


def check_W5001(ctx):
    rate = _sample_rate(ctx)
    if rate is None:
        return None
    if rate in constants.SAMPLE_RATE_WHITELIST:
        return None
    return issue("W5001", path=_meta_rel_path(ctx), n=rate)


def check_I5001(ctx):
    voice = _voice(ctx)
    if not voice.get("present"):
        return None
    if not _voice_dir_actual(ctx):
        return None
    for rel_path, missing in _voice_three_files(ctx):
        if not missing and rel_path.endswith(".ms"):
            return issue("I5001", path=_voice_dir_actual(ctx) or rel_path)
    return None


def check_I5002(ctx):
    rate = _sample_rate(ctx)
    if rate is None:
        return None
    return issue("I5002", path=_meta_rel_path(ctx), n=rate)


# ---------------------------------------------------------------------------
# 八、persona / lines 声明（E3012–E3014）
# ---------------------------------------------------------------------------


def check_E3012(ctx):
    persona = _persona(ctx)
    if not persona or _declared_path_unusable(persona):
        return None
    actual = _entry_actual(ctx, persona)
    if actual and ctx.source.has_file(actual):
        return None
    return issue("E3012", path=persona, persona=persona)


def check_E3013(ctx):
    lines = _lines(ctx)
    if not lines or _declared_path_unusable(lines):
        return None
    actual = _entry_actual(ctx, lines)
    if actual and ctx.source.has_file(actual):
        return None
    return issue("E3013", path=lines, lines=lines)


def check_E3014(ctx):
    contents = _raw_contents(ctx)
    if contents is None:
        return None
    results = []
    for field_name in ("persona", "lines"):
        if field_name not in contents:
            continue
        value = contents.get(field_name)
        if isinstance(value, str):
            continue
        results.append(issue("E3014", path=ctx.manifest_pathname(), field=field_name))
    return results


# ---------------------------------------------------------------------------
# 九、lines.json 结构与内容（E5005、E5006、W5002、W5003）
# ---------------------------------------------------------------------------


def check_E5005(ctx):
    items, error, path = _lines_cached(ctx)
    if not path:
        return None  # 没有台词库：E3013 / I3002 负责
    if items is not None and not error:
        return None
    return issue("E5005", path=path)


def check_E5006(ctx):
    items, error, path = _lines_cached(ctx)
    if items is None or error:
        return None
    results = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            results.append(issue("E5006", path=path, index=index + 1))
            continue
        key = item.get("key")
        text = item.get("text")
        if not isinstance(key, str) or not key.strip():
            results.append(issue("E5006", path=path, index=index + 1))
        elif not isinstance(text, str) or not text.strip():
            results.append(issue("E5006", path=path, index=index + 1))
    return results


def check_W5002(ctx):
    items, error, path = _lines_cached(ctx)
    if items is None or error:
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        ids = item.get("ids")
        w_ceil = item.get("w_ceil")
        if isinstance(ids, list) and isinstance(w_ceil, list) and len(ids) != len(w_ceil):
            return issue("W5002", path=path)
    return None


def check_W5003(ctx):
    items, error, path = _lines_cached(ctx)
    if items is None or error:
        return None
    meta, _meta_error = _meta(ctx)
    if not isinstance(meta, dict):
        return None
    symbols = meta.get("symbols")
    if not isinstance(symbols, list) or not symbols:
        return None
    limit = len(symbols)
    for item in items:
        if not isinstance(item, dict):
            continue
        ids = item.get("ids")
        if not isinstance(ids, list):
            continue
        for token in ids:
            if isinstance(token, int) and not isinstance(token, bool) and token >= limit:
                return issue("W5003", path=path)
    return None


# ---------------------------------------------------------------------------
# 十、运行时布局一致性（W3001–W3005）与人格/台词缺失提示（I3001、I3002）
# ---------------------------------------------------------------------------


def check_W3001(ctx):
    if _is_v3(ctx):
        return None  # 卡 v3 允许纯语音 / 3D 卡，外观可空
    if _raw_contents(ctx) is None:
        return None
    contents = _n_contents(ctx)
    if not contents:
        return None
    if _is_empty_card(ctx):
        return None  # 空卡只报 E3001
    if contents["avatar"].get("present"):
        return None
    if _anim(ctx).get("present"):
        return None  # contents.anim 也是自带外观（2026-12-12 起的 v2 PMX 卡）
    return issue("W3001", path=ctx.manifest_pathname())


def check_W3002(ctx):
    persona = _persona(ctx)
    if not persona:
        return None
    if _declared_path_unusable(persona):
        return None  # E6001–E6005 已经报过
    if persona == constants.PERSONA_FILE:
        return None
    return issue("W3002", path=persona)


def check_W3003(ctx):
    lines = _lines(ctx)
    directory = _voice_dir(ctx)
    if not lines or not directory:
        return None
    mirror = directory.rstrip("/") + "/" + constants.VOICE_LINES_FILE
    if lines == mirror:
        return None
    return issue("W3003", path=lines, runtime=mirror)


def check_W3004(ctx):
    lines = _lines(ctx)
    mirror = _mirror_lines_path(ctx)
    if not lines or not mirror:
        return None
    if not _voice_dir_actual(ctx):
        return None
    if _entry_exists(ctx, mirror):
        return None
    return issue("W3004", path=mirror)


def check_W3005(ctx):
    mirror = _mirror_lines_path(ctx)
    if not mirror or not _voice_dir_actual(ctx):
        return None
    if not _entry_exists(ctx, constants.VOICE_LINES_FILE) or not _entry_exists(ctx, mirror):
        return None
    root_actual = _entry_actual(ctx, constants.VOICE_LINES_FILE)
    mirror_actual = _entry_actual(ctx, mirror)
    if not root_actual or not mirror_actual:
        return None
    if root_actual == mirror_actual:
        return None
    root_bytes = _read(ctx, root_actual)
    mirror_bytes = _read(ctx, mirror_actual)
    if root_bytes is None or mirror_bytes is None:
        return None
    if root_bytes == mirror_bytes:
        return None
    return issue("W3005", path=mirror)


def check_I3001(ctx):
    if _n_contents(ctx) is None or _is_empty_card(ctx):
        return None
    persona = _persona(ctx)
    if not persona:
        return issue("I3001", path=ctx.manifest_pathname())
    if _declared_path_unusable(persona):
        return None
    actual = _entry_actual(ctx, persona)
    if not actual or not ctx.source.has_file(actual):
        return None
    if ctx.source.size(actual) == 0:
        return issue("I3001", path=persona)
    return None


def check_I3002(ctx):
    if _n_contents(ctx) is None or _is_empty_card(ctx):
        return None
    if _lines(ctx):
        return None
    return issue("I3002", path=ctx.manifest_pathname())


# ---------------------------------------------------------------------------
# 十一、manifest 元信息与优化提示（W2001–W2005）
# ---------------------------------------------------------------------------


def check_W2001(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    name = manifest.get("name")
    if isinstance(name, str) and len(name) > constants.NAME_MAX_RECOMMENDED:
        return issue("W2001", path=ctx.manifest_pathname())
    return None


def check_W2002(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None or "createdAt" not in manifest:
        return None
    value = manifest.get("createdAt")
    if isinstance(value, str) and re.fullmatch(constants.CREATED_AT_PATTERN, value):
        return None
    return issue("W2002", path=ctx.manifest_pathname())


def check_W2003(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None or "checks" not in manifest:
        return None
    return issue("W2003", path=ctx.manifest_pathname())


def check_W2004(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None or "minAppVersion" not in manifest:
        return None
    return issue("W2004", path=ctx.manifest_pathname())


def check_W2005(ctx):
    manifest = _manifest_dict(ctx)
    if manifest is None:
        return None
    results = []
    for key in manifest:
        if key not in constants.MANIFEST_KNOWN_KEYS:
            results.append(issue("W2005", path=ctx.manifest_pathname(), key=key))
    return results


# ---------------------------------------------------------------------------
# 十二、卡 v3（PACKER_HANDOFF §11 / §12.2）：anim / report.json / 贴图预算 / live2dHint
# ---------------------------------------------------------------------------


def _report_cached(ctx):
    """读 ``report.json``（带缓存）：返回 ``(present, obj, error, path)``。"""
    key = "report_json"
    if key in ctx._cache:
        return ctx._cache[key]
    present, obj, error, path = False, None, "", constants.REPORT_FILE
    if ctx.source is not None:
        actual = _entry_actual(ctx, constants.REPORT_FILE)
        if actual and ctx.source.has_file(actual):
            present = True
            path = actual
            obj, error = _read_json(ctx, actual)
    ctx._cache[key] = (present, obj, error, path)
    return ctx._cache[key]


_JPEG_SOF_MARKERS = frozenset(
    (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF)
)


def _jpeg_dimensions(head):
    """从 JPEG 头部找 SOF 段读宽高；找不到返回 ``None``。"""
    offset = 2
    size = len(head)
    while offset + 4 <= size:
        if head[offset] != 0xFF:
            offset += 1
            continue
        marker = head[offset + 1]
        if marker == 0xFF:
            offset += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        if marker == 0xD9:
            return None
        length = struct.unpack(">H", head[offset + 2:offset + 4])[0]
        if length < 2:
            return None
        if marker in _JPEG_SOF_MARKERS:
            if offset + 9 > size:
                return None
            height, width = struct.unpack(">HH", head[offset + 5:offset + 9])
            return (int(width), int(height))
        offset += 2 + length
    return None


def _texture_dimensions(head, name):
    """从文件头解析图片的 ``(w, h)``；认不出返回 ``None``（纯标准库）。"""
    if not head:
        return None
    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            if len(head) >= 24 and head[12:16] == b"IHDR":
                width, height = struct.unpack(">II", head[16:24])
                return (int(width), int(height))
            return None
        if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
            width, height = struct.unpack("<HH", head[6:10])
            return (int(width), int(height))
        if head[:2] == b"BM" and len(head) >= 26:
            width, height = struct.unpack("<ii", head[18:26])
            return (abs(int(width)), abs(int(height)))
        if head[:4] == b"DDS " and len(head) >= 20:
            height, width = struct.unpack("<II", head[12:20])
            return (int(width), int(height))
        if head[:4] == b"RIFF" and len(head) >= 30 and head[8:12] == b"WEBP":
            chunk = head[12:16]
            if chunk == b"VP8X":
                width = 1 + int.from_bytes(head[24:27], "little")
                height = 1 + int.from_bytes(head[27:30], "little")
                return (int(width), int(height))
            if chunk == b"VP8 ":
                width = struct.unpack("<H", head[26:28])[0] & 0x3FFF
                height = struct.unpack("<H", head[28:30])[0] & 0x3FFF
                return (int(width), int(height))
            if chunk == b"VP8L" and len(head) >= 25:
                bits = int.from_bytes(head[21:25], "little")
                return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
            return None
        if head[:2] == b"\xff\xd8":
            return _jpeg_dimensions(head)
        if name.lower().endswith(".tga") and len(head) >= 16:
            if (
                head[0] in (0, 1, 2, 3, 9, 10, 11)
                and head[1] in (0, 1)
                and head[2] in (1, 2, 3, 4, 9, 10, 11)
            ):
                width, height = struct.unpack("<HH", head[12:16])
                if width and height:
                    return (int(width), int(height))
    except (struct.error, ValueError):
        return None
    return None


def _texture_ref_key(value):
    """贴图路径归一化 key（``\\`` → ``/``、去 ``./``、小写），用于 W8002 去重。"""
    text = value.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lower()


def check_E8001(ctx):
    anim = _anim(ctx)
    if not anim.get("present"):
        return None
    if anim.get("type") != constants.ANIM_TYPE_LIVE2D:
        return None
    return issue("E8001", path=ctx.manifest_pathname())


def check_E8002(ctx):
    anim = _anim(ctx)
    if not anim.get("present"):
        return None
    anim_type = anim.get("type")
    if anim_type in constants.ANIM_TYPES:
        return None
    if anim_type == constants.ANIM_TYPE_LIVE2D:
        return None  # E8001 已经报过
    return issue(
        "E8002",
        path=ctx.manifest_pathname(),
        type=_fmt(anim_type) if anim_type else "(缺失)",
    )


def check_E8003(ctx):
    """§11.4 路径一致性：manifests.contents.anim.model 指向的文件必须真的在卡里。"""
    anim = _anim(ctx)
    if not anim.get("present") or anim.get("type") not in constants.ANIM_TYPES:
        return None
    model = anim.get("model")
    if not isinstance(model, str) or not model.strip():
        return issue("E8003", path=ctx.manifest_pathname(), model="(未填写)")
    if _declared_path_unusable(model):
        return None  # E6001–E6005 已经报过
    if ctx.source is None:
        return None
    actual = _entry_actual(ctx, model)
    if actual and ctx.source.has_file(actual):
        return None
    # 只大小写不同的路径由 E6006 负责（find_any 会返回近似条目）
    return issue("E8003", path=model, model=model)


def check_E8006(ctx):
    """contents.anim 声明的辅助文件（motion/idle/烘焙文件）必须在卡里存在。"""
    anim = _anim(ctx)
    if not anim.get("present") or anim.get("type") not in constants.ANIM_TYPES:
        return None
    if ctx.source is None:
        return None
    generated = {
        constants.RIG_FILE,
        constants.EXPRESSIONS_FILE,
        constants.MATERIALS_FILE,
        constants.IDLE_FILE,
    }
    results = []
    for field_name in constants.ANIM_AUX_PATH_FIELDS:
        value = anim.get(field_name)
        if not isinstance(value, str) or not value.strip():
            continue
        if ctx.mode == "dir" and value in generated:
            continue  # 打包时才生成的烘焙文件，源目录里还不存在
        if _declared_path_unusable(value):
            continue  # E6001–E6005 已经报过
        actual = _entry_actual(ctx, value)
        if actual and ctx.source.has_file(actual):
            continue
        results.append(issue("E8006", path=value, field=field_name))
    return results


def check_E8004(ctx):
    if ctx.mode != "lcard" or not _is_v3(ctx) or ctx.source is None:
        return None
    present, _obj, _error, _path = _report_cached(ctx)
    if present:
        return None
    return issue("E8004", path=constants.REPORT_FILE)


def check_E8005(ctx):
    if ctx.mode != "lcard":
        return None
    present, obj, error, path = _report_cached(ctx)
    if not present:
        return None
    if obj is None:
        return issue("E8005", path=path, detail=error or "不是合法 JSON")
    if not isinstance(obj, dict):
        return issue("E8005", path=path, detail="顶层不是 JSON 对象")
    results = []
    for key in constants.REPORT_REQUIRED_KEYS:
        if key not in obj:
            results.append(issue("E8005", path=path, detail="缺少字段 %s" % key))
            continue
        value = obj.get(key)
        if key == "version":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                results.append(issue("E8005", path=path, detail="version 必须是正整数"))
        elif key in constants.REPORT_DICT_KEYS:
            if not isinstance(value, dict):
                results.append(issue("E8005", path=path, detail="%s 必须是对象" % key))
        elif key in constants.REPORT_LIST_KEYS:
            if not isinstance(value, list):
                results.append(issue("E8005", path=path, detail="%s 必须是数组" % key))
    return results


def check_W8001(ctx):
    """§11.2：report.json.textures.bytesDecoded > 128 MB 时告警。"""
    if ctx.mode != "lcard":
        return None
    present, obj, _error, path = _report_cached(ctx)
    if not present or not isinstance(obj, dict):
        return None
    textures = obj.get("textures")
    if not isinstance(textures, dict):
        return None
    value = textures.get("bytesDecoded")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= constants.TEXTURE_BUDGET_BYTES:
        return None
    return issue("W8001", path=path, mb="%.1f" % (float(value) / (1024.0 * 1024.0)))


def check_W8002(ctx):
    """§11.1：有贴图最长边 > 2048（report.oversize + v3 卡扫图片头）。"""
    if ctx.mode != "lcard" or ctx.source is None:
        return None
    present, obj, _error, _path = _report_cached(ctx)
    oversized = {}
    report_keys = set()
    if present and isinstance(obj, dict):
        textures = obj.get("textures")
        if isinstance(textures, dict) and isinstance(textures.get("oversize"), list):
            for entry in textures["oversize"]:
                if not isinstance(entry, dict):
                    continue
                item_path = entry.get("path")
                if not isinstance(item_path, str) or not item_path:
                    item_path = "(未知贴图)"
                width = entry.get("w")
                height = entry.get("h")
                known = (
                    isinstance(width, int)
                    and not isinstance(width, bool)
                    and isinstance(height, int)
                    and not isinstance(height, bool)
                )
                if known and max(width, height) <= constants.TEXTURE_MAX_SIDE:
                    continue
                oversized[item_path] = (
                    str(width) if known else "?",
                    str(height) if known else "?",
                )
                report_keys.add(_texture_ref_key(item_path))
    if _is_v3(ctx):
        for name in ctx.source.files():
            lower = name.lower()
            if not lower.endswith(constants.TEXTURE_IMAGE_SUFFIXES):
                continue
            if any(
                _texture_ref_key(name) == key or _texture_ref_key(name).endswith("/" + key)
                for key in report_keys
            ):
                continue  # report.oversize 已经记过
            head = ctx.source.read_head(name, 262144)
            dims = _texture_dimensions(head or b"", name)
            if not dims:
                continue
            width, height = dims
            if max(width, height) > constants.TEXTURE_MAX_SIDE:
                oversized[name] = (str(width), str(height))
    results = []
    for item_path in sorted(oversized):
        width_text, height_text = oversized[item_path]
        results.append(issue("W8002", path=item_path, w=width_text, h=height_text))
    return results


def check_I8001(ctx):
    if not _is_v3(ctx):
        return None
    if _is_empty_card(ctx):
        return None  # 空卡只报 E3001
    if _hint(ctx).get("present"):
        return None
    return issue("I8001", path=ctx.manifest_pathname())


# ---------------------------------------------------------------------------
# 十二点五、角色语言校验（CardStudio 2.2；CARDSTUDIO_REQUEST_v2.2 §1）
#
# 只对 v3 卡生效（v1/v2 旧卡保持既有行为，不新增语言类问题）。
# 没有 voice（contents.voice 不存在或 voice.dir 为空）的 v3 卡不判语言、不报。
# 语言判定口径见 core/language.py（打包器与主程序共用）。
# ---------------------------------------------------------------------------


def _persona_text_for_language(ctx):
    """persona.txt 的文本；读不到/路径不可用返回 ``""``（→ other）。"""
    persona = _persona(ctx)
    if not isinstance(persona, str) or not persona or _declared_path_unusable(persona):
        return ""
    if ctx.source is None:
        return ""
    actual = _entry_actual(ctx, persona)
    if actual and ctx.source.has_file(actual):
        return _read_text(ctx, actual) or ""
    return ""


def _lines_text_for_language(ctx):
    """剧情库 lines.json 各条 ``text`` 拼接（与运行时读同一份：优先 vits/lines.json）。"""
    items, error, _path = _lines_cached(ctx)
    if items is None or error:
        return ""
    parts = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            parts.append(item["text"])
    return "\n".join(parts)


def _language_cached(ctx):
    """一次校验共享的语言判定（带缓存，不抛异常）。"""
    key = "language_info"
    if key in ctx._cache:
        return ctx._cache[key]
    voice_block = _voice(ctx)
    voice_dir = _voice_dir(ctx)
    has_voice = bool(voice_block.get("present")) and bool(voice_dir)
    meta_obj, meta_error, _meta_dir, _meta_path = _meta_cached(ctx)
    raw_declared = None
    if isinstance(ctx.manifest, dict):
        raw_declared = ctx.manifest.get("language")
    declared_value = raw_declared if language_mod.is_language_value(raw_declared) else None
    persona_text = _persona_text_for_language(ctx)
    lines_text = _lines_text_for_language(ctx)
    if has_voice:
        analysis = language_mod.analyze_card(
            meta_obj if isinstance(meta_obj, dict) else {},
            persona_text,
            lines_text,
            declared=declared_value,
        )
    else:
        analysis = language_mod.analyze_card(
            None, persona_text, lines_text, declared=declared_value
        )
    unknown_reason = ""
    if has_voice and analysis.get("voice") == "other":
        if not isinstance(meta_obj, dict):
            unknown_reason = meta_error or "meta.json 不存在或不可读"
        else:
            symbols = meta_obj.get("symbols")
            if not isinstance(symbols, list) or not symbols:
                unknown_reason = "symbols 缺失、不是非空数组"
            else:
                unknown_reason = "symbols 无法识别为日文/中文音素集（g2p_type 兜底也未能判定）"
    info = {
        "applicable": _is_v3(ctx) and _norm(ctx) is not None,
        "has_voice": has_voice,
        "analysis": analysis,
        "raw_declared": raw_declared,
        "declared": declared_value,
        "voice": analysis.get("voice"),
        "persona": analysis.get("persona"),
        "lines": analysis.get("lines"),
        "consistent": bool(analysis.get("consistent")),
        "meta": meta_obj,
        "meta_error": meta_error,
        "unknown_reason": unknown_reason,
    }
    ctx._cache[key] = info
    return info


def language_report(ctx):
    """v3 卡的 ``ValidationReport["language"]``（含 declared）；非 v3 返回 ``None``。"""
    if not _is_v3(ctx) or _norm(ctx) is None:
        return None
    return dict(_language_cached(ctx)["analysis"])


def check_W8102(ctx):
    """vits meta 读不到 / symbols 无法识别 → 标 other 的 warning（不阻止出卡）。"""
    if not _is_v3(ctx):
        return None
    info = _language_cached(ctx)
    if not info["has_voice"] or info["voice"] != "other":
        return None
    return issue(
        "W8102",
        path=_meta_rel_path(ctx),
        detail=info["unknown_reason"] or "语言无法识别",
    )


def check_E8101(ctx):
    """语音语言与人设/台词语言不一致 → error（文案列出三边具体值）。"""
    if not _is_v3(ctx):
        return None
    info = _language_cached(ctx)
    if not info["has_voice"] or info["consistent"]:
        return None
    detail = "voice=%s persona=%s lines=%s" % (
        info["voice"],
        info["persona"],
        info["lines"],
    )
    return issue("E8101", path=ctx.manifest_pathname(), detail=detail)


def check_E8103(ctx):
    """manifest.language 显式声明与 vits meta 推出且可判定的语言冲突 → error。"""
    if not _is_v3(ctx):
        return None
    info = _language_cached(ctx)
    if not info["has_voice"]:
        return None
    voice = info["voice"]
    declared = info["declared"]
    if declared is None or voice not in ("ja", "zh"):
        return None
    if declared == voice:
        return None
    return issue(
        "E8103",
        path=ctx.manifest_pathname(),
        declared=declared,
        voice=voice,
    )


def check_E8104(ctx):
    """manifest.language 值非法（只允许 ja / zh / other）→ error。"""
    if not _is_v3(ctx):
        return None
    info = _language_cached(ctx)
    raw = info["raw_declared"]
    if raw is None or language_mod.is_language_value(raw):
        return None
    return issue("E8104", path=ctx.manifest_pathname(), value=_fmt(raw))


# ---------------------------------------------------------------------------
# 执行顺序（SPEC §6.4；E6xxx 与几个未列出的码按评审结论插入）
# ---------------------------------------------------------------------------

RULE_PHASES = (
    # step 1：容器 / zip / 归档
    (
        "container",
        (
            check_E1001,
            check_E1004,
            check_E1006,
            check_E1007,
            check_E1008,
            check_E1009,
            check_E1010,
            check_E1011,
            check_W1001,
            check_W1002,
            check_W1003,
            check_W1004,
            check_W1005,
            check_I1001,
            check_I1002,
            check_I1003,
        ),
    ),
    # step 2：定位 manifest
    ("locate", (check_E1002, check_E1003, check_W1006)),
    # step 3：读 manifest（BOM / JSON）
    ("manifest-read", (check_E1005, check_E2001)),
    # step 4：format / version
    ("version", (check_E2002, check_E2003, check_E2004, check_I2003)),
    # step 5：id / name / contents
    ("identity", (check_E2005, check_E2006, check_E2007, check_E2008, check_E2009, check_I2002)),
    # step 5.5：清单路径安全（SPEC §6.4 未列出，评审结论插在归一化之后）
    ("manifest-paths", (check_E6001, check_E6002, check_E6003, check_E6004, check_E6005, check_E6006)),
    # step 6：归一化 + 外观
    (
        "avatar",
        (
            check_E3001,
            check_E3002,
            check_E3004,
            check_E3005,
            check_E3015,
            check_E3003,
            check_E4001,
            check_E4002,
            check_E4003,
            check_E4004,
            check_E4005,
            check_E4006,
            check_E4007,
            check_E4008,
            check_E4009,
            check_E4010,
            check_E4011,
            check_E4012,
            check_W4001,
            check_W4002,
            check_I4001,
            check_I4002,
        ),
    ),
    # step 7：语音三件套
    ("voice", (check_E3006, check_E3007, check_E3008, check_E3009, check_E5001)),
    # step 8：meta.json 字段
    (
        "meta",
        (
            check_E3010,
            check_E3011,
            check_E5002,
            check_E5003,
            check_E5004,
            check_W3007,
            check_W3008,
            check_W3009,
            check_W5001,
            check_W3006,
        ),
    ),
    # step 9：persona / lines 声明
    ("declarations", (check_E3012, check_E3013, check_E3014)),
    # step 10：lines.json 内容
    ("lines", (check_E5005, check_E5006, check_W5002, check_W5003)),
    # step 11：布局与运行时一致性
    ("layout", (check_W3001, check_W3002, check_W3003, check_W3004, check_W3005, check_I3001, check_I3002)),
    # step 11.5：卡 v3（anim / report.json / 贴图预算 / live2dHint，HANDOFF §11 / §12.2）
    (
        "v3",
        (
            check_E8001,
            check_E8002,
            check_E8003,
            check_E8006,
            check_E8004,
            check_E8005,
            check_W8001,
            check_W8002,
            check_I8001,
        ),
    ),
    # step 11.6：角色语言校验（CardStudio 2.2；只对 v3 卡生效）
    (
        "language",
        (
            check_E8101,
            check_E8103,
            check_E8104,
            check_W8102,
        ),
    ),
    # step 12：体积/优化提示（W2001–W2005、I*）
    (
        "metadata",
        (
            check_W2001,
            check_W2002,
            check_W2003,
            check_W2004,
            check_W2005,
            check_I5001,
            check_I5002,
        ),
    ),
    # step 13：目标目录重名（可选入参；未提供时跳过）
    ("target", (check_I2001,)),
)

#: 顺序展开后的函数列表
RULE_FUNCTIONS = tuple(func for _name, funcs in RULE_PHASES for func in funcs)

#: ``码 -> 函数``
RULES_BY_CODE = {func.__name__.replace("check_", ""): func for func in RULE_FUNCTIONS}

#: 按执行顺序排列的码
ALL_RULE_CODES = tuple(func.__name__.replace("check_", "") for func in RULE_FUNCTIONS)


def run_rule(func, ctx):
    """执行一条规则并把返回值统一成 issue 列表。"""
    result = func(ctx)
    if result is None:
        return []
    if isinstance(result, dict):
        return [result]
    return [item for item in result if item is not None]
