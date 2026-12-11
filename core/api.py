# -*- coding: utf-8 -*-
"""CardStudio 核心引擎的唯一对外入口。

GUI（``gui/app.py``）与 CLI（``cli.py``）只 import 本模块，不直接碰内部实现。

五个对外函数（签名固定，改动必须同步 GUI / CLI / SPEC）：

* :func:`validate`       —— 校验 .lcard 或素材目录，返回 ValidationReport
* :func:`pack`           —— 素材目录 → .lcard
* :func:`unpack`         —— .lcard → 素材目录
* :func:`inspect`        —— 只体检不落盘
* :func:`build_manifest` —— 按 SPEC 生成 v2 manifest

约定：预期内失败（文件不存在、zip 损坏、目录不存在、写盘失败）不抛裸异常，
统一转成 ``ValidationIssue`` 或 ``{"ok": False, ...}``；只有真正的编程错误
（例如传错类型、mode 取值非法）才抛异常。
"""

import json
import os

from . import container
from . import manifest as manifest_mod
from . import pack as pack_mod
from . import rules
from . import unpack as unpack_mod
from . import validate as validate_mod

__all__ = ["validate", "pack", "unpack", "inspect", "build_manifest"]


def validate(path, *, mode="auto", target_dir=None, meta=None):
    """校验一个 .lcard 或一个素材目录。

    :param path: 文件路径或素材目录路径。
    :param mode: ``'lcard'`` | ``'dir'`` | ``'auto'``（auto 按路径是文件还是目录判断）。
    :param target_dir: 可选；用于 I2001（目标目录已有同 id 卡），不传则不发。
    :param meta: 可选；素材目录模式下传入用户填的 ``{"id","name",...}``。
        不传时目录名只当占位，**不**因目录名生成的 id 不合法而报 E2006
        （用户还能在 GUI 里改）；``pack()`` 内部始终校验 id/name。
    :return: SPEC §6.0 的 ValidationReport::

        {"ok": bool, "parsable": bool, "importable": bool,
         "issues": [{"code","level","path","message","hint"}...],
         "normalized_manifest": dict | None}
    """
    return validate_mod.validate_path(
        path, mode=mode, target_dir=target_dir, meta=meta
    )


def pack(src_dir, out_path, *, meta=None, progress=None, cancel=None):
    """把素材目录打包成 .lcard。

    :param src_dir: 素材目录。
    :param out_path: 输出路径；缺省扩展名时自动补 ``.lcard``。
    :param meta: 用户填的 ``{"id","name","subtitle","author","view_hint"}``；
        缺省时 id/name 从目录名生成。
    :param progress: ``callback(done_bytes:int, total_bytes:int, current_name:str)``。
    :param cancel: ``callback() -> bool``，返回 True 则中止并清理半成品。
    :return: ``{"ok", "out_path", "bytes", "entries", "report", "source_report",
        "error"}``；``report`` 是对产物再跑一次 ``.lcard`` 校验的结果，
        ``source_report`` 是素材目录模式的结果（§6.6）。
    """
    return pack_mod.pack(src_dir, out_path, meta=meta, progress=progress, cancel=cancel)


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


def build_manifest(src_dir, meta=None):
    """按 SPEC §5.2 生成 v2 manifest（``contents.lines`` 指向 ``vits/lines.json``）。

    严格规避运行时布局：``persona.txt`` 在根、``contents.persona = "persona.txt"``、
    ``contents.lines = "vits/lines.json"``、``sampleRate`` 取自 ``vits/meta.json``。
    ``id`` / ``name`` 来自 ``meta``，缺省时从目录名生成；非法 ``id`` 不做清洗
    （交给校验报 E2006，SPEC §2.2 禁止静默截断）。
    """
    return manifest_mod.build_manifest(src_dir, meta)


#: 便于测试/工具查表：96 条校验规则的码（按 §6.4 执行顺序）
RULE_CODES = rules.ALL_RULE_CODES
