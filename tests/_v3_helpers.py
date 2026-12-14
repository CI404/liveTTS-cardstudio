# -*- coding: utf-8 -*-
"""卡 v3 测试夹具（不是 TestCase；以下划线开头，`unittest discover` 不会收集）。

约定：v3 基线卡（``v3_baseline_files`` + ``v3_baseline_manifest``）是**零问题**的
（无 I5001/I5002，也没有 I8001），方便断言「只多出目标码」。
"""

import json
import os
import struct
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _path in (str(_ROOT), str(_HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import constants  # noqa: E402

#: 统一时间戳（W2002 要求 ISO 8601 UTC）
CREATED_AT = "2026-12-14T00:00:00Z"


# ---------------------------------------------------------------------------
# 合成 PMX / 图片头
# ---------------------------------------------------------------------------


def _pmx_text(text):
    raw = text.encode("utf-16-le")
    return struct.pack("<i", len(raw)) + raw


def make_fake_pmx(textures=(), name="TestModel"):
    """最小 PMX 2.0 字节（0 顶点 / 0 面 / 指定贴图表），供 core.pmxlayout 解析。

    真正的 ``pmxkit.analyze`` 会解析失败——测试里通过 patch ``_load_pmxkit`` 控制。
    """
    globals_bytes = bytes([0, 0, 2, 1, 1, 2, 2, 2])
    parts = [
        b"PMX ",
        struct.pack("<f", 2.0),
        bytes([len(globals_bytes)]),
        globals_bytes,
        _pmx_text(name),
        _pmx_text(""),
        _pmx_text(""),
        _pmx_text(""),
        struct.pack("<i", 0),  # 顶点数
        struct.pack("<i", 0),  # 面索引数
        struct.pack("<i", len(textures)),  # 贴图数
    ]
    for texture in textures:
        parts.append(_pmx_text(texture))
    return b"".join(parts)


def png_header(width=64, height=64):
    """只带 PNG 签名 + IHDR 的最小字节（core.rules 的尺寸探测只读文件头）。"""
    ihdr = b"IHDR" + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr) - 4) + ihdr


# ---------------------------------------------------------------------------
# report.json
# ---------------------------------------------------------------------------


def default_report(**overrides):
    report = {
        "version": 1,
        "source": {"pmx": "pmx/model.pmx", "sizeBytes": 10},
        "counts": {key: 0 for key in constants.REPORT_COUNT_KEYS},
        "textures": {
            "used": 0,
            "loaded": 0,
            "missing": [],
            "converted": 0,
            "bytesBefore": 0,
            "bytesAfter": 0,
            "bytesDecoded": 0,
            "oversize": [],
        },
        "coverage": {"keyBones": "0/6", "blink": False, "mouth": False, "blush": False},
        "warnings": [],
        "errors": [],
    }
    report.update(overrides)
    return report


# ---------------------------------------------------------------------------
# v3 基线卡
# ---------------------------------------------------------------------------


def v3_baseline_manifest(**contents_overrides):
    contents = {
        "persona": "persona.txt",
        "lines": "lines.json",
        "anim": {"type": "pmx", "model": "pmx/model.pmx"},
        "live2dHint": {
            "names": ["V3Unit"],
            "motionGroups": ["Idle"],
            "paramSig": "sha1:" + "0" * 40,
            "textureCount": 1,
        },
    }
    contents.update(contents_overrides)
    return {
        "format": "lcard",
        "version": 3,
        "id": "v3unit",
        "name": "V3 单元测试卡",
        "subtitle": "",
        "author": "",
        "createdAt": CREATED_AT,
        "contents": contents,
    }


def v3_baseline_files():
    return {
        "persona.txt": "你是测试角色。".encode("utf-8"),
        "lines.json": json.dumps(
            {"lines": [{"key": "hi", "text": "你好"}]}, ensure_ascii=False
        ).encode("utf-8"),
        "pmx/model.pmx": make_fake_pmx(["tex/a.png"]),
        "pmx/tex/a.png": png_header(64, 64),
        "report.json": json.dumps(default_report(), ensure_ascii=False, indent=2).encode("utf-8"),
    }


def _to_bytes(value):
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def make_v3_card(
    path,
    manifest_obj=None,
    report_obj=None,
    files=None,
    remove=(),
    replace=None,
    extra=(),
):
    """合成一张 v3 卡。

    :param manifest_obj: manifest dict；缺省用 :func:`v3_baseline_manifest`。
    :param report_obj: report dict / bytes；缺省保留基线 report.json。
    :param files: 完整文件表；缺省用 :func:`v3_baseline_files`。
    :param remove: 要删掉的相对路径（如 ``["report.json"]``）。
    :param replace: ``{相对路径: bytes | str | dict}`` 覆盖/新增。
    :param extra: 额外的 ``(name, bytes)`` 原始条目。
    """
    table = dict(files) if files is not None else v3_baseline_files()
    if manifest_obj is not None:
        table["manifest.json"] = _to_bytes(manifest_obj)
    if report_obj is not None:
        table["report.json"] = _to_bytes(report_obj)
    for rel in remove:
        table.pop(rel, None)
    if replace:
        for rel, payload in replace.items():
            table[rel] = _to_bytes(payload) if not isinstance(payload, str) else payload.encode("utf-8")
    entries = [("manifest.json", table.pop("manifest.json", _to_bytes(v3_baseline_manifest())))]
    entries += sorted(table.items())
    entries += list(extra)
    return H.write_zip(path, entries)


# ---------------------------------------------------------------------------
# v3 素材目录（给 pack 用）
# ---------------------------------------------------------------------------


def make_v3_source(
    dest,
    pmx_rel="model.pmx",
    pmx_textures=("sourceimages\\body.png",),
    disk_textures=None,
    persona="你是测试角色。",
    lines=True,
):
    """构造一个带假 PMX 的素材目录（卡根 + PMX 在根目录）。

    :param pmx_rel: PMX 相对素材目录的路径。
    :param pmx_textures: PMX 贴图表里的原始引用串（``\\`` 分隔）。
    :param disk_textures: ``{PMX 引用串: 磁盘相对 PMX 目录的路径}`` 覆盖（测大小写不一致）；
        缺省按引用串逐字节建文件。
    :return: 素材目录的绝对路径（str）。
    """
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    if persona is not None:
        (root / "persona.txt").write_text(persona, encoding="utf-8")
    if lines:
        (root / "lines.json").write_text(
            json.dumps({"lines": [{"key": "hi", "text": "你好"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
    pmx_path = root / pmx_rel
    pmx_path.parent.mkdir(parents=True, exist_ok=True)
    pmx_path.write_bytes(make_fake_pmx(pmx_textures))
    mapping = disk_textures or {}
    for ref in pmx_textures:
        disk_rel = mapping.get(ref, ref)
        target = pmx_path.parent / disk_rel.replace("\\", "/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png_header(64, 64))
    return str(root)


def codes(report):
    return [item["code"] for item in report.get("issues", [])]


def issues_of(report, code):
    return [item for item in report.get("issues", []) if item["code"] == code]
