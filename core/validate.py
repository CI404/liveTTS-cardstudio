# -*- coding: utf-8 -*-
"""校验编排（SPEC §6.0 / §6.4 / §6.5）。

职责：

1. 把「.lcard 文件」或「素材目录」变成 :class:`core.rules.RuleContext`；
2. 按 SPEC §6.4 的顺序（``rules.RULE_PHASES``）**跑完全部规则**，一次收集
   所有问题，不遇到第一个错误就返回；
3. 算出 ``ok`` / ``parsable`` / ``importable`` / ``normalized_manifest``。

本模块对预期内失败（文件不存在、zip 损坏、目录不存在）一律返回
``ValidationReport``，不向调用方抛裸异常。
"""

import json
import os
from pathlib import Path

from . import constants
from . import container
from . import manifest
from . import rules
from .errors import LEVEL_ERROR, issue

__all__ = [
    "validate_path",
    "empty_report",
    "failed_report",
]


# ---------------------------------------------------------------------------
# 报告形状（SPEC §6.0：字段名固定）
# ---------------------------------------------------------------------------


def empty_report(issues=None, parsable=False, normalized=None):
    """构造一份 ValidationReport。"""
    issues = list(issues or [])
    ok = not any(item.get("level") == LEVEL_ERROR for item in issues)
    return {
        "ok": ok,
        "parsable": bool(parsable),
        "importable": bool(parsable) and ok,
        "issues": issues,
        "normalized_manifest": normalized,
    }


def failed_report(code, message_path="", **fields):
    """单条错误的失败报告（用于「文件/目录不存在」这类入口级失败）。"""
    issue_obj = issue(code, path=message_path, **fields)
    return {
        "ok": False,
        "parsable": False,
        "importable": False,
        "issues": [issue_obj],
        "normalized_manifest": None,
    }


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def _resolve_mode(path, mode):
    if mode == "auto":
        return "dir" if os.path.isdir(path) else "lcard"
    if mode not in ("lcard", "dir"):
        raise ValueError("mode 只能是 'lcard' / 'dir' / 'auto'")
    return mode


def validate_path(
    path,
    mode="auto",
    meta=None,
    target_dir=None,
    require_identity=None,
    *,
    fmt=None,
    pmx=None,
    live2d_hint=None,
    manifest_obj=None,
    extra_files=None,
    language=None,
):
    """校验一个 .lcard 或素材目录，返回 ValidationReport dict。

    :param path: 文件或目录路径。
    :param mode: ``'lcard'`` / ``'dir'`` / ``'auto'``（auto 按路径是目录还是文件判断）。
    :param meta: 仅素材目录模式使用：用户填的 ``{"id","name",...}``；
        缺省时 id/name 从目录名生成。
    :param target_dir: 可选，用于 I2001（目标目录已有同 id 卡）；缺省不发。
    :param require_identity: 是否校验 id/name。``None`` = 自动
        （.lcard 模式恒为 True；素材目录模式只在传了 ``meta`` 时为 True）。
        目录名只是占位，用户还能在 GUI 里改，所以纯目录预检不因目录名报 E2006；
        ``pack()`` 内部强制 True，非法 id 一定打不出来。
    :param fmt: 仅素材目录模式：``"auto"`` / ``"2"`` / ``"3"``（卡 v3，缺省 auto）。
    :param pmx: 仅素材目录模式：PMX 路径（相对素材目录或绝对路径）。
    :param live2d_hint: 仅素材目录模式：写进 ``contents.live2dHint`` 的 hint dict。
    :param manifest_obj: 仅素材目录模式：直接指定候选 manifest（``pack()`` 用最终
        写盘的 manifest 校验源目录，避免「候选 manifest 与产物不一致」）。
    :param extra_files: 仅素材目录模式：卡内虚拟路径 → 磁盘真实路径
        （PMX 贴图重排进 ``pmx/`` 的预演，见 :mod:`core.pmxlayout`）。
    :param language: 仅素材目录模式：显式声明候选 manifest 的 ``language``
        （``ja`` / ``zh`` / ``other``）；缺省按 ``vits/meta.json`` 推断。
    """
    try:
        path = os.fspath(path)
    except TypeError:
        raise TypeError("path 必须是 str 或 os.PathLike")
    resolved = _resolve_mode(path, mode)
    existing_ids = _existing_ids(target_dir)
    if require_identity is None:
        require_identity = resolved == "lcard" or meta is not None
    if resolved == "dir":
        return _validate_dir(
            path,
            meta=meta,
            existing_ids=existing_ids,
            require_identity=require_identity,
            fmt=fmt,
            pmx=pmx,
            live2d_hint=live2d_hint,
            manifest_obj=manifest_obj,
            extra_files=extra_files,
            language=language,
        )
    return _validate_lcard(path, existing_ids=existing_ids, require_identity=require_identity)


def _existing_ids(target_dir):
    """扫描目标目录里「已有卡」的 id（``*.lcard`` 文件名与子目录名）。"""
    if not target_dir:
        return None
    try:
        if not os.path.isdir(target_dir):
            return None
        names = set()
        for entry in os.scandir(target_dir):
            if entry.is_dir():
                names.add(entry.name)
            elif entry.name.lower().endswith(".lcard"):
                names.add(entry.name[: -len(".lcard")])
    except OSError:
        return None
    return names or None


# ---------------------------------------------------------------------------
# .lcard 模式
# ---------------------------------------------------------------------------


def _validate_lcard(path, existing_ids=None, require_identity=True):
    if not os.path.exists(path):
        return failed_report("E1001", detail="文件不存在：%s" % path)
    if os.path.isdir(path):
        return failed_report("E1001", detail="路径是目录，不是 .lcard：%s" % path)

    try:
        source = container.ZipSource(path)
    except OSError as exc:  # 打开 zip 本身没抛出，这里只是兜底
        return failed_report("E1001", detail="读取失败：%s" % exc)

    try:
        ctx = rules.RuleContext(
            mode="lcard",
            input_path=str(path),
            source=source,
            container=source.info,
            existing_ids=existing_ids,
            identity_required=bool(require_identity),
        )
        if source.info.error:
            ctx.container_error = source.info.error
        else:
            _prepare_manifest_ctx(ctx, source)
        issues = _run_rules(ctx)
        parsable = _compute_parsable(ctx, issues)
        normalized = ctx.normalized if parsable else None
        return _report(issues, parsable, normalized, rules.language_report(ctx))
    finally:
        source.close()


def _prepare_manifest_ctx(ctx, source):
    """定位并解析 manifest.json，把结果放进 ctx（失败时只记录错误，不抛）。"""
    location = container.locate_manifest(source.info.entries)
    ctx.manifest_location = location
    if location.kind not in ("root", "wrapped"):
        return
    if location.prefix:
        ctx.source = container.PrefixedSource(source, location.prefix)
    data = ctx.source.read(constants.MANIFEST_PATH)
    ctx.manifest_bytes = data
    if data is None:
        ctx.manifest_read_error = "读取 manifest 失败（条目损坏或被加密）"
        ctx.manifest_parse_error = ctx.manifest_read_error
        return
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        ctx.manifest_parse_error = "不是 UTF-8 文本（%s）" % exc
        return
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        ctx.manifest_parse_error = str(exc)
        return
    if not isinstance(parsed, dict):
        ctx.manifest_parse_error = "顶层不是 JSON 对象"
        return
    ctx.manifest = parsed
    try:
        ctx.normalized = manifest.normalize(parsed)
    except Exception as exc:  # 归一化必须防御性实现，不允许把 GUI 打挂
        ctx.manifest_parse_error = "归一化失败：%s" % exc
        ctx.normalized = None


# ---------------------------------------------------------------------------
# 素材目录模式
# ---------------------------------------------------------------------------


def _dir_aliases(root):
    """素材目录里「根 lines.json 会被打包器镜像成 vits/lines.json」的预演。"""
    aliases = {}
    root_lines = root / constants.VOICE_LINES_FILE
    voice_dir = root / constants.VOICE_DIR_DEFAULT
    mirror = voice_dir / constants.VOICE_LINES_FILE
    if root_lines.is_file() and not mirror.is_file():
        aliases[constants.VOICE_DIR_DEFAULT + "/" + constants.VOICE_LINES_FILE] = (
            constants.VOICE_LINES_FILE
        )
    return aliases


def _validate_dir(
    path,
    meta=None,
    existing_ids=None,
    require_identity=True,
    fmt=None,
    pmx=None,
    live2d_hint=None,
    manifest_obj=None,
    extra_files=None,
    language=None,
):
    root = Path(path)
    if not os.path.isdir(path):
        return failed_report("E1001", detail="素材目录不存在：%s" % path)
    if manifest_obj is None:
        try:
            info = manifest.build_manifest_info(
                str(root),
                meta,
                fmt=fmt,
                pmx=pmx,
                live2d_hint=live2d_hint,
                language=language,
            )
        except ValueError:
            raise  # format 非法是调用方编程错误
        except Exception as exc:  # build_manifest 是防御性的，这里只是兜底
            return failed_report("E1001", detail="生成 manifest 失败：%s" % exc)
        manifest_obj = info["manifest"]
        extra_files = info.get("extra_files") or None
    try:
        source = container.DirSource(root, aliases=_dir_aliases(root), extra_files=extra_files)
    except OSError as exc:
        return failed_report("E1001", detail="读取素材目录失败：%s" % exc)

    ctx = rules.RuleContext(
        mode="dir",
        input_path=str(root),
        source=source,
        existing_ids=existing_ids,
        identity_required=bool(require_identity),
    )
    ctx.manifest = manifest_obj
    ctx.manifest_bytes = manifest.dumps(manifest_obj)
    ctx.normalized = manifest.normalize(manifest_obj)

    issues = _run_rules(ctx)
    parsable = not source.error
    normalized = ctx.normalized if parsable else None
    report = _report(issues, parsable, normalized, rules.language_report(ctx))
    return report


# ---------------------------------------------------------------------------
# 规则执行与标志位
# ---------------------------------------------------------------------------


#: 依赖 ``contents`` 对象的阶段；manifest 里 contents 缺失/不是对象时整段跳过
#: （E2009 已经是这个缺陷的唯一报告码，避免后续内容规则刷屏）
_CONTENT_PHASES = frozenset(
    (
        "manifest-paths",
        "avatar",
        "voice",
        "meta",
        "declarations",
        "lines",
        "layout",
        "v3",
        "language",
    )
)


def _run_rules(ctx):
    # contents 整个缺失（E2009）→ 内容规则全部没有意义，整段跳过
    contents_missing = isinstance(ctx.manifest, dict) and not isinstance(
        ctx.manifest.get("contents"), dict
    )
    structure_blocked = False
    issues = []
    for phase_name, funcs in rules.RULE_PHASES:
        if structure_blocked and phase_name not in _ALWAYS_PHASES:
            continue
        if contents_missing and phase_name in _CONTENT_PHASES:
            continue
        for func in funcs:
            issues.extend(rules.run_rule(func, ctx))
        # format / version 非法时后续内容检查没有意义（SPEC §6.4「第 1–5 步失败会限制
        # 后续可检查范围」）；metadata 与 target 阶段仍然跑，保证一次报全
        if phase_name == "identity":
            codes = {item["code"] for item in issues}
            if codes & _STRUCTURE_BLOCKING_CODES:
                structure_blocked = True
    return issues


#: 结构级失败：出现这些码后不再做内容检查
_STRUCTURE_BLOCKING_CODES = frozenset(("E2001", "E2002", "E2003", "E2004", "E2009"))
#: 结构级失败后仍然要跑的阶段（清单元信息 / 目标目录重名）
_ALWAYS_PHASES = frozenset(("metadata", "target"))


def _report(issues, parsable, normalized, language_block=None):
    ok = not any(item.get("level") == LEVEL_ERROR for item in issues)
    report = {
        "ok": ok,
        "parsable": bool(parsable),
        "importable": bool(parsable) and ok,
        "issues": issues,
        "normalized_manifest": normalized,
    }
    # CardStudio 2.2：v3 卡带可选键 "language"（含 declared）；v1/v2 报告形状不变。
    if language_block is not None:
        report["language"] = language_block
    return report


def _compute_parsable(ctx, issues):
    """SPEC §6.5：zip 可读 + manifest 合法 + 必填字段类型正确。"""
    if ctx.container_error:
        return False
    location = ctx.manifest_location
    if location is None or location.kind not in ("root", "wrapped"):
        return False
    if ctx.manifest is None or ctx.normalized is None:
        return False
    codes = {item.get("code") for item in issues}
    # BOM 会让 App 的 JSON.parse 失败；结构字段类型错误同样不可解析
    blocking = {"E1005", "E2001", "E2002", "E2003", "E2004", "E2005", "E2008", "E2009"}
    return not (codes & blocking)
