# -*- coding: utf-8 -*-
"""解包 .lcard → 素材目录（必须防 zip 穿越）。

安全规则（SPEC §1.3 + §9.1 E6xxx 语义）：

* 条目名必须是安全的相对路径：不得以 ``/`` 开头、不得带盘符/UNC、
  不得含 ``..`` 段、不得含反斜杠（反斜杠条目按归一化后的名字落盘）。
* 落盘前用 ``resolve()`` + ``commonpath`` 二次确认目标仍在解包目录内，
  并拒绝写入符号链接。
* 重名条目只落第一次（E1006 已经报过）。

manifest 位于唯一包装目录（W1006）时，按 App 的「下沉一层」行为剥掉前缀再落盘。
"""

import os
import re
from pathlib import Path

from . import constants
from . import container
from . import validate as validate_mod
from .errors import issue

__all__ = ["unpack"]

#: Windows 上不能落盘的名字（`:` 会写进 NTFS 交换数据流）
_UNSAFE_NAME_CHARS = re.compile(constants.ILLEGAL_PATH_CHARS_PATTERN)


def _failure(dest_dir, report, error_code=None, entries=0, skipped=None, **fields):
    return {
        "ok": False,
        "dest_dir": str(dest_dir),
        "entries": entries,
        "report": report,
        "error": issue(error_code, **fields) if error_code else None,
        "skipped": list(skipped or []),
    }


def unpack(lcard_path, dest_dir):
    """解包到 ``dest_dir``（不存在则创建）。

    :return: ``{"ok", "dest_dir", "entries", "report", "error", "skipped"}``。
    """
    lcard_path = os.fspath(lcard_path) if lcard_path is not None else ""
    dest_dir = os.fspath(dest_dir) if dest_dir is not None else ""
    if not dest_dir:
        raise ValueError("dest_dir 不能为空")
    dest_path = Path(dest_dir).absolute()



    report = validate_mod.validate_path(lcard_path, mode="lcard")
    if not report.get("parsable"):
        return _failure(dest_path, report)

    source = container.ZipSource(lcard_path)
    try:
        if source.info.error:
            return _failure(dest_path, report)
        skipped = []
        prefix = ""
        location = container.locate_manifest(source.info.entries)
        if location is not None and location.kind == "wrapped":
            prefix = location.prefix + "/"

        try:
            dest_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _failure(
                dest_path, report, error_code="E7001", path=str(dest_path), detail=str(exc)
            )

        dest_root = dest_path.resolve()
        seen = set()
        count = 0
        for entry in source.info.entries:
            if entry.is_dir:
                continue
            rel_path = entry.name
            if prefix:
                if not rel_path.startswith(prefix):
                    skipped.append(entry.name)
                    continue
                rel_path = rel_path[len(prefix):]
            if not container.is_safe_entry_name(rel_path):
                skipped.append(entry.name)
                continue
            if _UNSAFE_NAME_CHARS.search(rel_path):
                # Windows 不能落盘的名字（: ? * < > | 等），跳过而不是报错
                skipped.append(entry.name)
                continue
            if rel_path in seen:
                skipped.append(entry.name)
                continue
            seen.add(rel_path)
            data = source.read(entry.name)
            if data is None:
                skipped.append(entry.name)
                continue
            try:
                _safe_write(dest_root, rel_path, data)
            except OSError as exc:
                return _failure(
                    dest_path,
                    report,
                    error_code="E7001",
                    entries=count,
                    skipped=skipped,
                    path=str(dest_path / rel_path),
                    detail=str(exc),
                )
            count += 1
    finally:
        source.close()

    return {
        "ok": True,
        "dest_dir": str(dest_path),
        "entries": count,
        "report": report,
        "error": None,
        "skipped": skipped,
    }


def _safe_write(dest_root, rel_path, data):
    """在解包根内落盘一个条目；越界或符号链接一律拒绝。"""
    target = (dest_root / Path(*rel_path.split("/"))).resolve()
    if target == dest_root or dest_root not in target.parents:
        raise OSError("拒绝写入解包目录之外的路径：%s" % rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.is_symlink():
        raise OSError("拒绝写入符号链接：%s" % rel_path)
    with open(target, "wb") as handle:
        handle.write(data)
