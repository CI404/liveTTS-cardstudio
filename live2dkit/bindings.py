# -*- coding: utf-8 -*-
"""live2dkit.bindings —— §12.5 ``live2d_bindings.json`` 的读写与合并。

文件形状::

    {"version": 1,
     "bindings": {
       "hk416": {"modelId": "hk416_full", "confidence": "high",
                 "basis": ["explicit", "paramSig"],
                 "boundAt": "2026-12-14T08:00:00Z", "source": "packager"}
     }}

写入规则（§12.5「用户选择优先」）：
- ``write_bindings`` 先读磁盘已有内容再合并：别的卡的绑定不会被覆盖或丢弃；
- 磁盘上已有条目的 ``source == "user"`` 时，非 user 的写入（打包器）不会覆盖它；
  新写入是 ``source == "user"`` 则照常覆盖（用户改选）；
- 同一张卡两次 packager 写入，以后者为准；
- 新条目缺 ``boundAt`` 时补当前 UTC 时间（``YYYY-MM-DDTHH:MM:SSZ``），缺 ``source`` 时补 ``"packager"``；
- 文件损坏（非法 JSON / 结构不对）时 ``read_bindings`` 抛 ``ValueError``，
  ``write_bindings`` 也会抛错而**不会**用新内容覆盖坏文件（避免把用户数据冲掉）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

__all__ = ["read_bindings", "write_bindings", "empty_bindings", "BINDINGS_VERSION"]

BINDINGS_VERSION = 1
SOURCE_PACKAGER = "packager"
SOURCE_USER = "user"


def empty_bindings():
    """§12.5 的空骨架。"""
    return {"version": BINDINGS_VERSION, "bindings": {}}


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_bindings(path):
    """读 bindings 文件；不存在（或空文件）返回 ``{"version": 1, "bindings": {}}``。

    JSON 非法 / 顶层不是对象 / ``bindings`` 不是对象 / 某条绑定不是对象 → ``ValueError``。
    """
    file_path = os.fspath(path)
    if not os.path.exists(file_path):
        return empty_bindings()
    with open(file_path, "r", encoding="utf-8-sig") as handle:
        text = handle.read()
    if not text.strip():
        return empty_bindings()
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("bindings 文件不是合法 JSON: %s (%s)" % (file_path, exc)) from exc
    if not isinstance(data, dict):
        raise ValueError("bindings 文件顶层必须是 JSON 对象: %s" % file_path)
    bindings = data.get("bindings", {})
    if not isinstance(bindings, dict):
        raise ValueError("bindings 字段必须是对象: %s" % file_path)
    for card_id, entry in bindings.items():
        if not isinstance(entry, dict):
            raise ValueError("bindings[%r] 必须是对象: %s" % (card_id, file_path))
    doc = dict(data)
    version = doc.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        version = BINDINGS_VERSION
    doc["version"] = version
    doc["bindings"] = bindings
    return doc


def _normalize_incoming(bindings):
    """接受完整文档 ``{"version","bindings"}`` 或裸映射 ``{card_id: entry}``。"""
    if not isinstance(bindings, dict):
        raise TypeError("write_bindings 需要 dict（完整 bindings 文档或 {card_id: entry} 映射）")
    if "bindings" in bindings and isinstance(bindings.get("bindings"), dict):
        incoming = bindings["bindings"]
    else:
        incoming = bindings
    for card_id, entry in incoming.items():
        if not isinstance(card_id, str):
            raise TypeError("binding 的卡 id 必须是字符串: %r" % (card_id,))
        if not isinstance(entry, dict):
            raise TypeError("bindings[%r] 必须是对象" % card_id)
    return incoming


def _write_json_atomic(path, doc):
    absolute = os.path.abspath(path)
    directory = os.path.dirname(absolute)
    if directory:
        os.makedirs(directory, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    tmp_path = "%s.tmp.%d" % (absolute, os.getpid())
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, absolute)
    except BaseException:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def write_bindings(path, bindings):
    """合并写入 bindings（UTF-8 无 BOM、2 空格缩进、LF、原子替换）。

    ``bindings`` 可以是完整文档（``{"version": 1, "bindings": {...}}``）或
    ``{card_id: entry}`` 裸映射。磁盘上已有的其他卡绑定保留；已有 ``source == "user"``
    的条目不会被非 user 写入覆盖。返回 ``None``。
    """
    file_path = os.fspath(path)
    incoming = _normalize_incoming(bindings)

    existing = read_bindings(file_path)  # 损坏文件在这里抛 ValueError，不会覆盖
    merged = dict(existing.get("bindings", {}))

    for card_id, entry in incoming.items():
        current = merged.get(card_id)
        incoming_source = entry.get("source")
        if (
            isinstance(current, dict)
            and current.get("source") == SOURCE_USER
            and incoming_source != SOURCE_USER
        ):
            continue  # 用户手选优先
        new_entry = dict(entry)
        bound_at = new_entry.get("boundAt")
        if not isinstance(bound_at, str) or not bound_at.strip():
            new_entry["boundAt"] = _utc_now()
        if not isinstance(incoming_source, str) or not incoming_source.strip():
            new_entry["source"] = SOURCE_PACKAGER
        merged[card_id] = new_entry

    # 保留磁盘文件里可能存在的其它顶层键（向前兼容），但 version/bindings 以本契约为准
    out = {
        key: value
        for key, value in existing.items()
        if key not in ("version", "bindings")
    }
    doc = {"version": BINDINGS_VERSION, "bindings": merged}
    doc.update(out)
    _write_json_atomic(file_path, doc)
    return None
