# -*- coding: utf-8 -*-
"""CardStudio 核心引擎的唯一对外入口。

GUI（``gui/app.py``）与 CLI（``cli.py``）只 import 本模块，不直接碰内部实现。

对外函数（签名固定，改动必须同步 GUI / CLI / SPEC）：

* :func:`validate`       —— 校验 .lcard 或素材目录，返回 ValidationReport
* :func:`pack`           —— 素材目录 → .lcard（v2 Live2D / v3 卡，按素材或 ``fmt``）
* :func:`unpack`         —— .lcard → 素材目录
* :func:`inspect`        —— 只体检不落盘
* :func:`build_manifest` —— 生成 manifest（``fmt="auto"`` 时按素材自动选 v2 / v3）
* :func:`hint_from_live2d` —— 从 Live2D 模型目录生成 ``live2dHint``（live2dkit 可选依赖）
* :func:`match_live2d`   —— 卡 ↔ Live2D 模型库匹配并写 bindings.json（live2dkit 可选依赖）

约定：预期内失败（文件不存在、zip 损坏、目录不存在、写盘失败）不抛裸异常，
统一转成 ``ValidationIssue`` 或 ``{"ok": False, ...}``；只有真正的编程错误
（例如传错类型、mode 取值非法）才抛异常。
"""

import json
import os

from . import container
from . import live2d as live2d_mod
from . import manifest as manifest_mod
from . import pack as pack_mod
from . import rules
from . import unpack as unpack_mod
from . import validate as validate_mod

__all__ = [
    "validate",
    "pack",
    "unpack",
    "inspect",
    "build_manifest",
    "hint_from_live2d",
    "match_live2d",
]


def validate(
    path,
    *,
    mode="auto",
    target_dir=None,
    meta=None,
    fmt=None,
    pmx=None,
    live2d_hint=None,
    language=None,
):
    """校验一个 .lcard 或一个素材目录。

    :param path: 文件路径或素材目录路径。
    :param mode: ``'lcard'`` | ``'dir'`` | ``'auto'``（auto 按路径是文件还是目录判断）。
    :param target_dir: 可选；用于 I2001（目标目录已有同 id 卡），不传则不发。
    :param meta: 可选；素材目录模式下传入用户填的 ``{"id","name",...}``。
        不传时目录名只当占位，**不**因目录名生成的 id 不合法而报 E2006
        （用户还能在 GUI 里改）；``pack()`` 内部始终校验 id/name。
    :param fmt: 可选；素材目录模式下指定候选 manifest 的写入版本 ``"auto"`` / ``"2"`` / ``"3"``。
    :param pmx: 可选；素材目录模式下指定 PMX 路径（相对素材目录或绝对路径）。
    :param live2d_hint: 可选；素材目录模式下写进 ``contents.live2dHint`` 的 dict。
    :param language: 可选；素材目录模式下显式声明候选 manifest 的 ``language``
        （``ja`` / ``zh`` / ``other``）；缺省按 ``vits/meta.json`` 推断。
    :return: SPEC §6.0 的 ValidationReport::

        {"ok": bool, "parsable": bool, "importable": bool,
         "issues": [{"code","level","path","message","hint"}...],
         "normalized_manifest": dict | None,
         "language": {"voice","persona","lines","consistent","declared"} | 仅 v3 卡}
    """
    return validate_mod.validate_path(
        path,
        mode=mode,
        target_dir=target_dir,
        meta=meta,
        fmt=fmt,
        pmx=pmx,
        live2d_hint=live2d_hint,
        language=language,
    )


def pack(
    src_dir,
    out_path,
    *,
    meta=None,
    progress=None,
    cancel=None,
    fmt=None,
    pmx=None,
    live2d_hint=None,
    language=None,
):
    """把素材目录打包成 .lcard。

    :param src_dir: 素材目录。
    :param out_path: 输出路径；缺省扩展名时自动补 ``.lcard``。
    :param meta: 用户填的 ``{"id","name","subtitle","author","view_hint"}``；
        缺省时 id/name 从目录名生成。
    :param progress: ``callback(done_bytes:int, total_bytes:int, current_name:str)``。
    :param cancel: ``callback() -> bool``，返回 True 则中止并清理半成品。
    :param fmt: ``"auto"`` / ``"2"`` / ``"3"``；缺省取 ``meta["format"]``，再缺省 auto：
        有 pmx/gltf/image 内容写 v3；只有 live2d 内容写 v2；``"2"``/``"3"`` 强制。
    :param pmx: PMX 路径（相对素材目录或绝对路径）；缺省自动扫描素材目录 ``*.pmx``。
    :param live2d_hint: 写进 ``contents.live2dHint`` 的 dict（CLI ``--hint-from`` 算出来）。
    :param language: 显式声明 v3 的 ``manifest.language``（``ja`` / ``zh`` / ``other``）；
        缺省按 ``vits/meta.json`` 符号表推断（写入 ``--format 3`` 的 manifest 顶层）。
    :return: ``{"ok", "out_path", "bytes", "entries", "report", "source_report",
        "error", "report_json", "manifest_version"}``；``report`` 是对产物再跑一次
        ``.lcard`` 校验的结果，``source_report`` 是素材目录模式的结果（§6.6）。
    """
    return pack_mod.pack(
        src_dir,
        out_path,
        meta=meta,
        progress=progress,
        cancel=cancel,
        fmt=fmt,
        pmx=pmx,
        live2d_hint=live2d_hint,
        language=language,
    )


def unpack(lcard_path, dest_dir):
    """解包 .lcard 到目录（防 zip 穿越）。

    :return: ``{"ok", "dest_dir", "entries", "report", "error", "skipped"}``。
    """
    return unpack_mod.unpack(lcard_path, dest_dir)


def inspect(lcard_path):
    """只体检不落盘：返回 ValidationReport 加上容器统计。

    :return: report 的全部字段，外加 ``entries``（文件条目数）、
        ``uncompressed_bytes``（解压后总字节）、``manifest``（原始 manifest 或 None）、
        ``top_level``（顶层名字列表）。
    """
    lcard_path = os.fspath(lcard_path) if lcard_path is not None else ""
    report = validate_mod.validate_path(lcard_path, mode="lcard")
    result = dict(report)

    info = container.inspect_container(lcard_path)
    top_level = sorted({entry.name.split("/", 1)[0] for entry in info.entries if entry.name})
    result["entries"] = len(info.file_entries)
    result["uncompressed_bytes"] = info.total_uncompressed
    result["manifest"] = _read_raw_manifest(lcard_path, info)
    result["top_level"] = top_level
    return result


def _read_raw_manifest(lcard_path, info):
    """读取原始 manifest（不归一化）；读不到返回 None。"""
    if info.error:
        return None
    source = container.ZipSource(lcard_path)
    try:
        location = container.locate_manifest(info.entries)
        if location.kind not in ("root", "wrapped"):
            return None
        prefix = location.prefix + "/" if location.prefix else ""
        data = source.read(prefix + "manifest.json")
        if data is None:
            return None
        try:
            parsed = json.loads(data.decode("utf-8-sig"))
        except (UnicodeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None
    finally:
        source.close()


def build_manifest(src_dir, meta=None, **kwargs):
    """生成 manifest（``fmt="auto"`` 默认：Live2D 素材写 v2，pmx/gltf/image 素材写 v3）。

    严格规避运行时布局：``persona.txt`` 在根、``contents.persona = "persona.txt"``、
    ``contents.lines = "vits/lines.json"``、``sampleRate`` 取自 ``vits/meta.json``。
    ``id`` / ``name`` 来自 ``meta``，缺省时从目录名生成；非法 ``id`` 不做清洗
    （交给校验报 E2006，SPEC §2.2 禁止静默截断）。

    关键字参数：``fmt``（``"auto"`` / ``"2"`` / ``"3"``）、``pmx``（PMX 路径）、
    ``live2d_hint``（hint dict）、``language``（``ja`` / ``zh`` / ``other``）；也可写在
    ``meta["format"]`` / ``meta["pmx"]`` / ``meta["live2d_hint"]`` / ``meta["language"]`` 里。
    """
    return manifest_mod.build_manifest(src_dir, meta, **kwargs)


def hint_from_live2d(model_dir):
    """从 Live2D 模型目录算 ``live2dHint``（``live2dkit.build_hint`` 的可选依赖桥）。

    :return: ``{"ok", "hint", "error", "error_kind"}``；``live2dkit`` 未合入时
        ``ok=False`` 且 ``error_kind="live2dkit_missing"``（CLI 退出码 2）。
    """
    return live2d_mod.hint_from_live2d(model_dir)


def match_live2d(card_path, models_dir, out_path=""):
    """按 HANDOFF §12.4 匹配卡与 Live2D 模型库，并写 ``bindings.json``（§12.5）。

    :param card_path: ``.lcard`` 文件或卡目录（目录缺 manifest.json 时按素材目录构建候选 manifest）。
    :param models_dir: Live2D 模型库目录（或单个模型目录）。
    :param out_path: bindings.json 输出路径；给空串则只匹配不落盘。
    :return: ``{"ok", "card_id", "candidates", "binding", "live2dMatch",
        "bindings_path", "written", "error", "error_kind"}``。
    """
    return live2d_mod.match_live2d(card_path, models_dir, out_path)


#: 便于测试/工具查表：全部校验规则的码（旧 96 条 + 卡 v3 9 条 + 语言 4 条，按执行顺序）
RULE_CODES = rules.ALL_RULE_CODES
