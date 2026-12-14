# -*- coding: utf-8 -*-
"""pmxkit 单元测试：合成 PMX 写入器覆盖解析/语义/morph/贴图/烘焙的边界。

真实模型测试见 ``test_pmxkit_real.py``。本文件不依赖 F: 盘夹具，可在任意机器上跑。
"""

from __future__ import annotations

import json
import math
import os
import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

_CARDSTUDIO = Path(__file__).resolve().parent.parent
if str(_CARDSTUDIO) not in sys.path:
    sys.path.insert(0, str(_CARDSTUDIO))

import pmxkit  # noqa: E402
from pmxkit import bake, morph, semantic, textures  # noqa: E402
from pmxkit.pmx import PmxError, parse_pmx  # noqa: E402

# ────────────────────────────── 合成 PMX 骨架模板 ──────────────────────────────

SKELETON_TEMPLATE = [
    ("root", (0, 0, 0), None),
    ("center", (0, 8.2, 0), "root"),
    ("groove", (0, 8.2, 0), "center"),
    ("waist", (0, 10.2, 0), "groove"),
    ("lowerBody", (0, 10.7, 0), "waist"),
    ("upperBody", (0, 10.8, 0), "waist"),
    ("upperBody2", (0, 13.2, 0), "upperBody"),
    ("neck", (0, 15.2, 0), "upperBody2"),
    ("head", (0, 16.2, 0), "neck"),
    ("eyeL", (0.45, 16.9, -0.6), "head"),
    ("eyeR", (-0.45, 16.9, -0.6), "head"),
    ("shoulderL", (0.75, 15.1, -0.1), "upperBody2"),
    ("shoulderR", (-0.75, 15.1, -0.1), "upperBody2"),
    ("armL", (1.2, 15.1, 0), "shoulderL"),
    ("armR", (-1.2, 15.1, 0), "shoulderR"),
    ("elbowL", (2.7, 13.6, 0), "armL"),
    ("elbowR", (-2.7, 13.6, 0), "armR"),
    ("wristL", (4.1, 12.2, 0), "elbowL"),
    ("wristR", (-4.1, 12.2, 0), "elbowR"),
    ("handL", (4.5, 11.8, 0), "wristL"),
    ("handR", (-4.5, 11.8, 0), "wristR"),
    ("legL", (0.9, 10.5, 0), "lowerBody"),
    ("legR", (-0.9, 10.5, 0), "lowerBody"),
    ("kneeL", (0.9, 6.3, 0), "legL"),
    ("kneeR", (-0.9, 6.3, 0), "legR"),
    ("ankleL", (0.9, 1.7, 0), "kneeL"),
    ("ankleR", (-0.9, 1.7, 0), "kneeR"),
    ("toeL", (0.9, 0.7, -1.5), "ankleL"),
    ("toeR", (-0.9, 0.7, -1.5), "ankleR"),
    ("mouth", (0, 15.7, -0.9), "head"),
    ("jaw", (0, 15.3, -0.8), "head"),
]

JP_NAMES = {
    "root": "全ての親", "center": "センター", "groove": "グルーブ", "waist": "腰",
    "lowerBody": "下半身", "upperBody": "上半身", "upperBody2": "上半身2", "neck": "首",
    "head": "頭", "eyeL": "左目", "eyeR": "右目", "shoulderL": "左肩", "shoulderR": "右肩",
    "armL": "左腕", "armR": "右腕", "elbowL": "左ひじ", "elbowR": "右ひじ",
    "wristL": "左手首", "wristR": "右手首", "handL": "左手先", "handR": "右手先",
    "legL": "左足", "legR": "右足", "kneeL": "左ひざ", "kneeR": "右ひざ",
    "ankleL": "左足首", "ankleR": "右足首", "toeL": "左つま先", "toeR": "右つま先",
    "mouth": "口", "jaw": "あご",
}
EN_NAMES = {
    "root": "Root", "center": "Center", "groove": "Groove", "waist": "Waist",
    "lowerBody": "LowerBody", "upperBody": "UpperBody", "upperBody2": "UpperBody2",
    "neck": "Neck", "head": "Head", "eyeL": "Eye_L", "eyeR": "Eye_R",
    "shoulderL": "Shoulder_L", "shoulderR": "Shoulder_R", "armL": "Arm_L", "armR": "Arm_R",
    "elbowL": "Elbow_L", "elbowR": "Elbow_R", "wristL": "Wrist_L", "wristR": "Wrist_R",
    "handL": "Hand_L", "handR": "Hand_R", "legL": "Leg_L", "legR": "Leg_R",
    "kneeL": "Knee_L", "kneeR": "Knee_R", "ankleL": "Ankle_L", "ankleR": "Ankle_R",
    "toeL": "Toe_L", "toeR": "Toe_R", "mouth": "Mouth", "jaw": "Jaw",
}
CN_NAMES = {
    "root": "根骨", "center": "中心", "groove": "律动", "waist": "腰",
    "lowerBody": "下半身", "upperBody": "上半身", "upperBody2": "胸腔", "neck": "脖子",
    "head": "头部", "eyeL": "左眼", "eyeR": "右眼", "shoulderL": "左肩", "shoulderR": "右肩",
    "armL": "左臂", "armR": "右臂", "elbowL": "左肘", "elbowR": "右肘",
    "wristL": "左手腕", "wristR": "右手腕", "handL": "左手掌", "handR": "右手掌",
    "legL": "左腿", "legR": "右腿", "kneeL": "左膝盖", "kneeR": "右膝盖",
    "ankleL": "左脚踝", "ankleR": "右脚踝", "toeL": "左脚尖", "toeR": "右脚尖",
    "mouth": "嘴", "jaw": "下巴",
}
ROMAJI_NAMES = {
    "root": "subeteoyakata", "center": "sentaa", "groove": "guruubu", "waist": "koshi",
    "lowerBody": "kahanshin", "upperBody": "jouhanshin", "upperBody2": "jouhanshin2",
    "neck": "kubi", "head": "atama", "eyeL": "hidarime", "eyeR": "migime",
    "shoulderL": "hidarikata", "shoulderR": "migikata", "armL": "hidariude", "armR": "migiude",
    "elbowL": "hidarihiji", "elbowR": "migihiji", "wristL": "hidaritekubi",
    "wristR": "migitekubi", "handL": "hidaritesaki", "handR": "migitesaki",
    "legL": "hidariashi", "legR": "migiashi", "kneeL": "hidarihiza", "kneeR": "migihiza",
    "ankleL": "hidariashikubi", "ankleR": "migiashikubi", "toeL": "hidaritsumasaki",
    "toeR": "migitsumasaki", "mouth": "kuchi", "jaw": "ago",
}

SKELETON_VERTICES = [
    (0, 17.6, 0), (0, 0.2, 0), (4.5, 11.8, 0), (-4.5, 11.8, 0),
    (0, 9, 0), (0, 16, 0), (0.5, 16.8, -0.6), (-0.5, 16.8, -0.6),
]
SKELETON_FACES = [0, 1, 2, 2, 3, 4, 4, 5, 6, 6, 7, 0]

#: 让 mouth/jaw 走结构回退（低置信 0.4）而不是标准名：用来测 bake 层把 low 归入 unresolved
FIXTURE_NAMES = dict(JP_NAMES)
FIXTURE_NAMES.update({"mouth": "口Dummy", "jaw": "あごDummy"})


def make_bone_dicts(names: dict[str, str] | None = None, name_en: dict[str, str] | None = None):
    idx = {key: i for i, (key, _pos, _parent) in enumerate(SKELETON_TEMPLATE)}
    out = []
    for key, pos, parent in SKELETON_TEMPLATE:
        out.append(
            {
                "name": (names or {}).get(key, key),
                "name_en": (name_en or {}).get(key, ""),
                "position": pos,
                "parent": -1 if parent is None else idx[parent],
            }
        )
    return out


def make_simple_doc(
    names: dict[str, str] | None = None,
    name_en: dict[str, str] | None = None,
    positions=None,
    faces=None,
):
    bones = make_bone_dicts(names, name_en)
    if positions is None:
        positions = [c for p in SKELETON_VERTICES for c in p]
        faces = SKELETON_FACES
    bone_objs = [
        SimpleNamespace(
            name=b["name"], name_en=b["name_en"], position=b["position"],
            parent_index=b["parent"], parentIndex=b["parent"],
        )
        for b in bones
    ]
    return SimpleNamespace(
        bones=bone_objs,
        positions=list(positions),
        vertex_count=len(positions) // 3,
        faces=list(faces or []),
    )


# ────────────────────────────── 合成 PMX 写入器 ──────────────────────────────

_PANEL_ID = {"hidden": 0, "eyebrow": 1, "eye": 2, "mouth": 3, "other": 4}
_MORPH_TYPE_ID = {
    "group": 0, "vertex": 1, "bone": 2, "uv": 3, "uv1": 4, "uv2": 5, "uv3": 6,
    "uv4": 7, "material": 8, "flip": 9, "impulse": 10,
}
_WIDTH_FMT_SIGNED = {1: "b", 2: "h", 4: "i"}
_WIDTH_FMT_UNSIGNED = {1: "B", 2: "H", 4: "I"}


class _Writer:
    def __init__(self, encoding: int = 1):
        self.buf = bytearray()
        self.encoding = encoding

    def u8(self, v):
        self.buf += struct.pack("<B", v & 0xFF)
        return self

    def u16(self, v):
        self.buf += struct.pack("<H", v & 0xFFFF)
        return self

    def u32(self, v):
        self.buf += struct.pack("<I", v & 0xFFFFFFFF)
        return self

    def i32(self, v):
        self.buf += struct.pack("<i", int(v))
        return self

    def f32(self, v):
        self.buf += struct.pack("<f", float(v))
        return self

    def f(self, values):
        for v in values:
            self.f32(v)
        return self

    def text(self, value: str):
        raw = str(value).encode("utf-16-le" if self.encoding == 0 else "utf-8")
        self.buf += struct.pack("<i", len(raw)) + raw
        return self

    def index(self, value: int, width: int, signed: bool):
        fmt = (_WIDTH_FMT_SIGNED if signed else _WIDTH_FMT_UNSIGNED)[width]
        self.buf += struct.pack("<" + fmt, int(value))
        return self

    def raw(self, data: bytes):
        self.buf += data
        return self


def build_pmx(
    *,
    version: float = 2.0,
    encoding: int = 1,
    widths: dict[str, int] | None = None,
    add_uv: int = 0,
    name: str = "pmxkit_fixture",
    name_en: str = "pmxkit_fixture_en",
    comment: str = "合成夹具",
    comment_en: str = "fixture",
    vertices: list[dict] | None = None,
    faces: list[int] | None = None,
    textures: list[str] | None = None,
    materials: list[dict] | None = None,
    bones: list[dict] | None = None,
    morphs: list[dict] | None = None,
    display_frames: list[dict] | None = None,
    rigid_bodies: list[dict] | None = None,
    joints: list[dict] | None = None,
    soft_body_count: int | None = None,
    trailing: bytes = b"",
    header_globals_extra: bytes = b"",
) -> bytes:
    widths = {
        "vertex": 2, "texture": 1, "material": 1, "bone": 2, "morph": 1, "rigidBody": 1,
        **(widths or {}),
    }
    vertices = vertices if vertices is not None else [
        {"p": (0, 0, 0), "wt": 0, "bones": [0]},
        {"p": (1, 0, 0), "wt": 0, "bones": [0]},
        {"p": (0, 1, 0), "wt": 0, "bones": [0]},
    ]
    if faces is None:
        faces = [0, 1, 2]
    textures = list(textures or [])
    if materials is None:
        materials = [{"name": "Mat0"}]
    bones = list(bones or [])
    morphs = list(morphs or [])
    display_frames = list(display_frames or [])
    rigid_bodies = list(rigid_bodies or [])
    joints = list(joints or [])
    vertex_width = widths["vertex"]
    texture_width = widths["texture"]
    material_width = widths["material"]
    bone_width = widths["bone"]
    morph_width = widths["morph"]
    rigid_width = widths["rigidBody"]

    w = _Writer(encoding)
    w.raw(b"PMX ").f32(version).u8(8 + len(header_globals_extra))
    w.u8(encoding).u8(add_uv)
    w.u8(vertex_width).u8(texture_width).u8(material_width).u8(bone_width).u8(morph_width).u8(rigid_width)
    w.raw(header_globals_extra)
    w.text(name).text(name_en).text(comment).text(comment_en)

    # vertices
    w.u32(len(vertices))
    for v in vertices:
        p = v.get("p", (0, 0, 0))
        n = v.get("n", (0, 1, 0))
        uv = v.get("uv", (0, 0))
        w.f((p[0], p[1], p[2], n[0], n[1], n[2], uv[0], uv[1]))
        if add_uv:
            extra = list(v.get("add_uv") or [0.0] * (add_uv * 4))
            extra = (extra + [0.0] * (add_uv * 4))[: add_uv * 4]
            w.f(extra)
        wt = v.get("wt", 0)
        w.u8(wt)
        b = v.get("bones", [0, 0, 0, 0])
        if wt == 0:
            w.index(b[0], bone_width, True)
        elif wt == 1:
            w.index(b[0], bone_width, True).index(b[1], bone_width, True)
            w.f32(v.get("weights", [0.5, 0.5])[0])
        elif wt in (2, 4):
            for k in range(4):
                w.index(b[k] if k < len(b) else 0, bone_width, True)
            ws = list(v.get("weights", [0.4, 0.3, 0.2, 0.1]))
            w.f(ws[:4] + [0.0] * max(0, 4 - len(ws)))
        elif wt == 3:
            w.index(b[0], bone_width, True).index(b[1], bone_width, True)
            w.f32(v.get("weights", [0.5, 0.5])[0])
            sdef = v.get("sdef", {})
            w.f(sdef.get("c", (0, 0, 0)))
            w.f(sdef.get("r0", (0, 0, 0)))
            w.f(sdef.get("r1", (0, 0, 0)))
        else:
            raise ValueError("测试写入器不支持的权重类型 %r" % wt)
        w.f32(v.get("edge", 1.0))
    # faces
    w.u32(len(faces))
    for i in faces:
        w.index(i, vertex_width, False)
    # textures
    w.u32(len(textures))
    for t in textures:
        w.text(t)
    # materials
    w.u32(len(materials))
    for m in materials:
        w.text(m.get("name", "Mat"))
        w.text(m.get("name_en", ""))
        w.f(m.get("diffuse", (0.8, 0.7, 0.6, 1.0)))
        w.f(m.get("specular", (0, 0, 0)))
        w.f32(m.get("specular_power", 0.0))
        w.f(m.get("ambient", (0, 0, 0)))
        w.u8(m.get("flags", 0))
        w.f(m.get("edge_color", (0, 0, 0, 1)))
        w.f32(m.get("edge_size", 1.0))
        w.index(m.get("texture", -1), texture_width, True)
        w.index(m.get("sphere", -1), texture_width, True)
        w.u8(m.get("sphere_mode", 0))
        toon_mode = m.get("toon_mode", 1)
        w.u8(toon_mode)
        if toon_mode == 0:
            w.index(m.get("toon_index", -1), texture_width, True)
        elif toon_mode == 1:
            w.u8(m.get("toon_internal", 0))
        w.text(m.get("memo", ""))
        w.i32(m.get("surface_count", len(faces)))
    # bones
    w.u32(len(bones))
    for b in bones:
        w.text(b.get("name", ""))
        w.text(b.get("name_en", ""))
        w.f(b.get("position", (0, 0, 0)))
        w.index(b.get("parent", -1), bone_width, True)
        w.i32(b.get("layer", 0))
        flags = b.get("flags", 0x0002)
        w.u16(flags)
        if flags & 0x0001:
            w.index(b.get("tail_bone_index", 0), bone_width, True)
        else:
            w.f(b.get("tail_offset", (0, 1, 0)))
        if flags & (0x0040 | 0x0080 | 0x0100):
            inherit = b.get("inherit") or {}
            w.index(inherit.get("parent", 0), bone_width, True)
            w.f32(inherit.get("weight", 1.0))
        if flags & 0x0400:
            w.f(b.get("fixed_axis", (1, 0, 0)))
        if flags & 0x0800:
            axis = b.get("local_axis") or {}
            w.f(axis.get("x", (1, 0, 0)))
            w.f(axis.get("z", (0, 0, 1)))
        if flags & 0x1000:
            w.i32(b.get("external_parent", 0))
        if flags & 0x0020:
            ik = b.get("ik") or {}
            w.index(ik.get("target", 0), bone_width, True)
            w.i32(ik.get("loop", 1))
            w.f32(ik.get("limit", 0.5))
            links = ik.get("links") or []
            w.u32(len(links))
            for link in links:
                w.index(link.get("bone", 0), bone_width, True)
                if link.get("limit") is None:
                    w.u8(0)
                else:
                    w.u8(1)
                    w.f(link["limit"][0])
                    w.f(link["limit"][1])
    # morphs
    w.u32(len(morphs))
    for m in morphs:
        w.text(m.get("name", "morph"))
        w.text(m.get("name_en", ""))
        panel = m.get("panel", "other")
        w.u8(_PANEL_ID[panel] if isinstance(panel, str) else panel)
        mtype = m.get("type", "vertex")
        type_id = _MORPH_TYPE_ID[mtype] if isinstance(mtype, str) else mtype
        w.u8(type_id)
        entries = list(m.get("entries") or [])
        w.u32(len(entries))
        if type_id in (0, 9):
            for e in entries:
                w.index(e[0], morph_width, True).f32(e[1])
        elif type_id == 1:
            for e in entries:
                w.index(e[0], vertex_width, False).f(e[1:4])
        elif type_id == 2:
            for e in entries:
                w.index(e[0], bone_width, True).f(e[1:4]).f(e[4:8])
        elif 3 <= type_id <= 7:
            for e in entries:
                w.index(e[0], vertex_width, False).f(e[1:5])
        elif type_id == 8:
            for e in entries:
                values = list(e[2]) if len(e) > 2 else [0.0] * 28
                values = (values + [0.0] * 28)[:28]
                w.index(e[0], material_width, True).u8(e[1] if len(e) > 1 else 0).f(values)
        elif type_id == 10:
            for e in entries:
                w.index(e[0], rigid_width, True).u8(e[1]).f(e[2:5]).f(e[5:8])
        elif entries:
            raise ValueError("测试写入器不支持的 morph 类型 %r" % mtype)
    # display frames
    w.u32(len(display_frames))
    for fr in display_frames:
        w.text(fr.get("name", "frame"))
        w.text(fr.get("name_en", ""))
        w.u8(fr.get("special", 0))
        elements = fr.get("elements") or []
        w.u32(len(elements))
        for etype, index in elements:
            w.u8(0 if etype == "bone" else 1)
            if etype == "bone":
                w.index(index, bone_width, True)
            else:
                w.index(index, morph_width, True)
    # rigid bodies
    w.u32(len(rigid_bodies))
    for rb in rigid_bodies:
        w.text(rb.get("name", "rb"))
        w.text(rb.get("name_en", ""))
        w.index(rb.get("bone", 0), bone_width, True)
        w.u8(rb.get("group", 0))
        w.u16(rb.get("collision_mask", 0xFFFF))
        w.u8(rb.get("shape", 0))
        w.f(rb.get("size", (1, 1, 1)))
        w.f(rb.get("position", (0, 0, 0)))
        w.f(rb.get("rotation", (0, 0, 0)))
        w.f32(rb.get("mass", 1.0))
        w.f32(rb.get("linear_damping", 0.5))
        w.f32(rb.get("angular_damping", 0.5))
        w.f32(rb.get("restitution", 0.0))
        w.f32(rb.get("friction", 0.5))
        w.u8(rb.get("physics_mode", 0))
    # joints
    w.u32(len(joints))
    for j in joints:
        w.text(j.get("name", "joint"))
        w.text(j.get("name_en", ""))
        w.u8(j.get("type", 0))
        w.index(j.get("rigid_a", 0), rigid_width, True)
        w.index(j.get("rigid_b", 0), rigid_width, True)
        w.f(j.get("position", (0, 0, 0)))
        w.f(j.get("rotation", (0, 0, 0)))
        w.f(j.get("movement_min", (0, 0, 0)))
        w.f(j.get("movement_max", (0, 0, 0)))
        w.f(j.get("rotation_min", (0, 0, 0)))
        w.f(j.get("rotation_max", (0, 0, 0)))
        w.f(j.get("spring_movement", (0, 0, 0)))
        w.f(j.get("spring_rotation", (0, 0, 0)))
    if version >= 2.05 - 1e-4:
        w.u32(0 if soft_body_count is None else soft_body_count)
    w.raw(trailing)
    return bytes(w.buf)


# ────────────────────────────── 贴图小工具 ──────────────────────────────

def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + tag + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def png_header_only(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IEND", b"")
    )


def tiny_png(width: int, height: int, pixel=(255, 0, 0, 255)) -> bytes:
    raw = b"".join(b"\x00" + bytes(pixel) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )


def jpeg_header_only(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", height, width) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def bmp_header_only(width: int, height: int) -> bytes:
    return (
        b"BM" + struct.pack("<I", 54) + b"\x00\x00\x00\x00" + struct.pack("<I", 54)
        + struct.pack("<I", 40) + struct.pack("<i", width) + struct.pack("<i", height)
        + struct.pack("<HH", 1, 24)
    )


def tga_header_only(width: int, height: int) -> bytes:
    return bytes([0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0]) + struct.pack("<HH", width, height) + bytes([24, 0x20])


def make_tga(width: int, height: int, pixels, *, rle: bool = False, top_origin: bool = True) -> bytes:
    """pixels: 行优先 (r,g,b) 列表（自上而下）。"""
    header = bytearray(18)
    header[2] = 10 if rle else 2
    header[12:14] = struct.pack("<H", width)
    header[14:16] = struct.pack("<H", height)
    header[16] = 24
    header[17] = 0x20 if top_origin else 0x00
    body = bytearray()
    rows = list(range(height))
    if not top_origin:
        rows.reverse()
    for y in rows:
        row_pixels = [pixels[y * width + x] for x in range(width)]
        if rle:
            i = 0
            while i < width:
                run = 1
                while i + run < width and run < 128 and row_pixels[i + run] == row_pixels[i]:
                    run += 1
                body.append(0x80 | (run - 1))
                r, g, b = row_pixels[i]
                body += bytes([b, g, r])
                i += run
        else:
            for r, g, b in row_pixels:
                body += bytes([b, g, r])
    return bytes(header) + bytes(body)


# ══════════════════════════════ 1. PMX 解析 ══════════════════════════════

class PmxParserTests(unittest.TestCase):
    def test_minimal_parse_and_fields(self):
        data = build_pmx(
            name="测试模型", name_en="TestModelEN", comment="注释", comment_en="comment",
            vertices=[
                {"p": (1.5, 2.5, -3.5), "n": (0, 0, 1), "uv": (0.25, 0.75), "wt": 0, "bones": [0], "edge": 2.0},
                {"p": (0, 0, 0), "wt": 0, "bones": [0]},
                {"p": (0, 1, 0), "wt": 0, "bones": [0]},
            ],
            faces=[0, 1, 2],
            textures=["tex/a.png", "tex\\b.png"],
            materials=[
                {
                    "name": "肌", "name_en": "skin", "diffuse": (0.9, 0.8, 0.7, 0.5),
                    "specular": (0.1, 0.2, 0.3), "specular_power": 5.0, "ambient": (0.01, 0.02, 0.03),
                    "flags": 0x1F, "edge_color": (0, 0, 0, 1), "edge_size": 0.25,
                    "texture": 1, "sphere": 0, "sphere_mode": 2, "toon_mode": 1, "toon_internal": 3,
                    "memo": "memo", "surface_count": 3,
                }
            ],
            bones=[
                {"name": "センター", "name_en": "Center", "position": (0, 8, 0), "parent": -1},
                {"name": "上半身", "name_en": "UpperBody", "position": (0, 12, 0), "parent": 0},
            ],
            morphs=[
                {"name": "まばたき", "name_en": "blink", "panel": "eye", "type": "vertex", "entries": [(0, 0.1, 0.2, 0.3)]},
                {"name": "組", "name_en": "grp", "panel": "other", "type": "group", "entries": [(0, 1.0)]},
            ],
            display_frames=[{"name": "枠", "elements": [("bone", 0), ("morph", 0)]}],
            rigid_bodies=[{"name": "rb0", "bone": 1, "shape": 1, "size": (1, 2, 3), "mass": 2.5}],
            joints=[{"name": "jt0", "type": 0, "rigid_a": 0, "rigid_b": 0}],
            version=2.0,
        )
        doc = parse_pmx(data)
        self.assertEqual(doc.name, "测试模型")
        self.assertEqual(doc.name_en, "TestModelEN")
        self.assertEqual(doc.comment, "注释")
        self.assertEqual(doc.comment_en, "comment")
        self.assertEqual(doc.header.version_label, "2.0")
        self.assertEqual(doc.header.encoding_name, "utf-8")
        self.assertEqual(doc.counts, {
            "vertices": 3, "triangles": 1, "materials": 1, "bones": 2,
            "morphs": 2, "rigidBodies": 1, "joints": 1,
        })
        v = doc.vertices
        self.assertEqual(tuple(v.positions[0:3]), (1.5, 2.5, -3.5))
        self.assertEqual(tuple(v.normals[0:3]), (0.0, 0.0, 1.0))
        self.assertEqual(tuple(v.uvs[0:2]), (0.25, 0.75))
        self.assertEqual(v.edge_scales[0], 2.0)
        self.assertEqual(list(v.weight_types), [0, 0, 0])
        self.assertEqual(list(doc.faces), [0, 1, 2])
        self.assertEqual(doc.textures, ["tex/a.png", "tex\\b.png"])
        m = doc.materials[0]
        self.assertEqual((m.name, m.name_en), ("肌", "skin"))
        self.assertAlmostEqual(m.diffuse[3], 0.5, places=6)
        self.assertAlmostEqual(m.specular_power, 5.0, places=5)
        self.assertEqual(m.texture_index, 1)
        self.assertEqual(m.sphere_texture_index, 0)
        self.assertEqual(m.sphere_mode, 2)
        self.assertEqual((m.toon_mode, m.toon_internal), (1, 3))
        self.assertEqual(m.flags, 0x1F)
        self.assertTrue(m.double_sided)
        self.assertTrue(m.has_edge)
        self.assertEqual(m.memo, "memo")
        self.assertEqual(m.surface_count, 3)
        self.assertEqual(doc.bones[0].name, "センター")
        self.assertEqual(doc.bones[1].parent_index, 0)
        self.assertEqual(doc.bones[1].position, (0.0, 12.0, 0.0))
        self.assertEqual(doc.bones[0].tail_offset, (0.0, 1.0, 0.0))
        self.assertEqual(doc.morphs[0].panel_name, "eye")
        self.assertEqual(doc.morphs[0].type_name, "vertex")
        self.assertEqual(list(doc.morphs[0].data["indices"]), [0])
        self.assertEqual(list(doc.morphs[1].data["indices"]), [0])
        self.assertEqual(doc.display_frame_count, 1)
        self.assertEqual(doc.rigid_body_count, 1)
        self.assertEqual(doc.rigid_bodies[0].name, "rb0")
        self.assertEqual(doc.rigid_bodies[0].mass, 2.5)
        self.assertEqual(doc.joint_count, 1)
        self.assertEqual(doc.joints[0].name, "jt0")
        self.assertEqual(doc.soft_body_count, 0)

    def test_text_encodings_and_dirty_strings(self):
        for encoding in (0, 1):
            data = build_pmx(
                encoding=encoding, name="頭テスト", name_en="Héad", comment="中文注释", comment_en="c",
                bones=[{"name": "センター", "name_en": "Center", "position": (0, 8, 0), "parent": -1}],
                vertices=[{"p": (0, 0, 0), "wt": 0, "bones": [0]}],
                faces=[],
                materials=[],
            )
            doc = parse_pmx(data)
            self.assertEqual(doc.name, "頭テスト")
            self.assertEqual(doc.name_en, "Héad")
            self.assertEqual(doc.comment, "中文注释")
            self.assertEqual(doc.header.encoding, encoding)
            self.assertEqual(doc.header.encoding_name, "utf-16le" if encoding == 0 else "utf-8")
        # BOM + 尾部 NUL 去掉
        w = _Writer(1)
        w.raw(b"PMX ").f32(2.0).u8(8).u8(1).u8(0).u8(2).u8(1).u8(1).u8(2).u8(1).u8(2)
        raw_name = b"\xef\xbb\xbfhi\x00\x00"
        w.i32(len(raw_name)).raw(raw_name)
        for _ in range(3):
            w.text("")
        w.u32(0).u32(0).u32(0).u32(0).u32(0).u32(0).u32(0).u32(0).u32(0)
        doc = parse_pmx(bytes(w.buf))
        self.assertEqual(doc.name, "hi")

    def test_dynamic_index_widths(self):
        for widths in (
            {"vertex": 1, "texture": 2, "material": 2, "bone": 1, "morph": 2, "rigidBody": 1},
            {"vertex": 4, "texture": 4, "material": 4, "bone": 4, "morph": 4, "rigidBody": 4},
        ):
            bones = [
                {"name": "センター", "name_en": "Center", "position": (0, 8, 0), "parent": -1},
                {"name": "頭", "name_en": "Head", "position": (0, 16, 0), "parent": 0},
            ]
            data = build_pmx(
                widths=widths,
                vertices=[{"p": (0, 0, 0)}, {"p": (1, 0, 0)}, {"p": (0, 1, 0)}],
                faces=[0, 1, 2],
                textures=["a.png", "b.png"],
                materials=[{"name": "M", "texture": 1, "toon_mode": 0, "toon_index": 0}],
                bones=bones,
                morphs=[
                    {"name": "g", "type": "group", "entries": [(1, 0.5)]},
                    {"name": "v", "type": "vertex", "entries": [(2, 1, 2, 3)]},
                ],
            )
            doc = parse_pmx(data)
            self.assertEqual(doc.header.index_sizes, widths)
            self.assertEqual(doc.materials[0].texture_index, 1)
            self.assertEqual(doc.materials[0].toon_index, 0)
            self.assertEqual(doc.bones[1].parent_index, 0)
            self.assertEqual(list(doc.morphs[0].data["indices"]), [1])
            self.assertEqual(list(doc.morphs[1].data["indices"]), [2])
            self.assertEqual(doc.faces[2], 2)

    def test_pmx21_soft_body_and_new_morph_types(self):
        data = build_pmx(
            version=2.1,
            bones=[{"name": "センター", "position": (0, 8, 0), "parent": -1}],
            vertices=[{"p": (0, 0, 0), "wt": 0, "bones": [0]}],
            faces=[],
            textures=["t.png"],
            materials=[{"name": "M", "texture": 0}],
            rigid_bodies=[{"name": "rb"}],
            joints=[{"name": "j", "type": 0, "rigid_a": 0, "rigid_b": 0}],
            morphs=[
                {"name": "flipm", "type": "flip", "entries": [(0, 1.0)]},
                {"name": "imp", "type": "impulse", "entries": [(0, 1, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6)]},
            ],
            soft_body_count=2,
            trailing=b"\xde\xad\xbe\xef" * 4,
        )
        doc = parse_pmx(data)
        self.assertEqual(doc.header.version_label, "2.1")
        self.assertEqual(doc.soft_body_count, 2)
        self.assertTrue(any("软体" in w for w in doc.warnings))
        self.assertEqual(doc.morphs[0].type_name, "flip")
        self.assertEqual(doc.morphs[1].type_name, "impulse")
        self.assertEqual(list(doc.morphs[1].data["indices"]), [0])
        for got, want in zip(doc.morphs[1].data["velocities"], [0.1, 0.2, 0.3]):
            self.assertAlmostEqual(got, want, places=6)
        for got, want in zip(doc.morphs[1].data["torques"], [0.4, 0.5, 0.6]):
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(doc.counts["rigidBodies"], 1)
        self.assertEqual(doc.counts["joints"], 1)

    def test_pmx21_unsupported_joint_type_stops_cleanly(self):
        data = build_pmx(
            version=2.1,
            bones=[],
            vertices=[{"p": (0, 0, 0)}],
            faces=[],
            materials=[],
            joints=[{"name": "j0", "type": 0}, {"name": "j1", "type": 2}, {"name": "j2", "type": 0}],
        )
        doc = parse_pmx(data)
        self.assertEqual(doc.joint_count, 3)
        self.assertEqual(len(doc.joints), 2)
        self.assertTrue(any("关节" in w and "未支持" in w for w in doc.warnings))

    def test_all_weight_types(self):
        vertices = [
            {"p": (0, 0, 0), "wt": 0, "bones": [0]},
            {"p": (1, 0, 0), "wt": 1, "bones": [0, 1], "weights": (0.25, 0.75)},
            {"p": (2, 0, 0), "wt": 2, "bones": [0, 1, 2, 3], "weights": (0.1, 0.2, 0.3, 0.4)},
            {"p": (3, 0, 0), "wt": 3, "bones": [1, 2], "weights": (0.6, 0.4),
             "sdef": {"c": (1, 2, 3), "r0": (4, 5, 6), "r1": (7, 8, 9)}},
            {"p": (4, 0, 0), "wt": 4, "bones": [0, 1, 2, 3], "weights": (0.4, 0.3, 0.2, 0.1)},
        ]
        data = build_pmx(
            vertices=vertices, faces=[0, 1, 2],
            bones=[{"name": f"b{i}", "position": (0, i, 0), "parent": -1 if i == 0 else i - 1} for i in range(4)],
        )
        doc = parse_pmx(data)
        v = doc.vertices
        self.assertEqual(list(v.weight_types), [0, 1, 2, 3, 4])
        self.assertEqual(v.weight_stats(), {"BDEF1": 1, "BDEF2": 1, "BDEF4": 1, "SDEF": 1, "QDEF": 1})
        self.assertEqual(v.bone_indices[0:4].tolist(), [0, -1, -1, -1])
        self.assertEqual(v.bone_indices[8:12].tolist(), [0, 1, 2, 3])
        self.assertAlmostEqual(v.bone_weights[4], 0.25, places=6)
        self.assertAlmostEqual(v.bone_weights[5], 0.75, places=6)
        self.assertAlmostEqual(v.bone_weights[8], 0.1, places=6)
        self.assertAlmostEqual(v.bone_weights[11], 0.4, places=6)
        self.assertIsNotNone(v.sdef)
        self.assertEqual(v.sdef["count"], 1)
        self.assertEqual(list(v.sdef["c"][9:12]), [1.0, 2.0, 3.0])
        self.assertEqual(list(v.sdef["r0"][9:12]), [4.0, 5.0, 6.0])
        self.assertEqual(list(v.sdef["r1"][9:12]), [7.0, 8.0, 9.0])
        self.assertTrue(any("SDEF" in w for w in doc.warnings))

    def test_additional_uv_and_bone_optional_fields(self):
        bone_with_ik = {
            "name": "足ＩＫ", "name_en": "LegIK", "position": (0, 1, 0), "parent": 0,
            "flags": 0x0001 | 0x0020 | 0x0040 | 0x0080 | 0x0100 | 0x0400 | 0x0800 | 0x1000,
            "tail_bone_index": 1,
            "inherit": {"parent": 0, "weight": 0.5},
            "fixed_axis": (1, 0, 0),
            "local_axis": {"x": (1, 0, 0), "z": (0, 0, 1)},
            "external_parent": 7,
            "ik": {"target": 0, "loop": 40, "limit": 0.4,
                   "links": [{"bone": 0, "limit": None}, {"bone": 1, "limit": ((-1, -1, -1), (1, 1, 1))}]},
        }
        data = build_pmx(
            add_uv=2,
            vertices=[
                {"p": (0, 0, 0), "wt": 0, "bones": [0], "add_uv": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]},
                {"p": (1, 0, 0), "wt": 0, "bones": [0]},
            ],
            faces=[0, 1, 0],
            bones=[{"name": "センター", "parent": -1}, bone_with_ik],
            display_frames=[{"name": "f", "elements": []}],
            rigid_bodies=[{"name": "rb", "bone": 1}],
            joints=[{"name": "j", "type": 0}],
        )
        doc = parse_pmx(data)
        self.assertEqual(doc.header.additional_uv_count, 2)
        for got, want in zip(doc.vertices.additional_uvs[0:8], [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]):
            self.assertAlmostEqual(got, want, places=6)
        b = doc.bones[1]
        self.assertEqual(b.flags & 0x0020, 0x0020)
        self.assertEqual(b.tail_bone_index, 1)
        self.assertIsNone(b.tail_offset)
        self.assertEqual(b.inherit["parent_index"], 0)
        self.assertAlmostEqual(b.inherit["weight"], 0.5, places=6)
        self.assertTrue(b.inherit["local"] and b.inherit["rotation"] and b.inherit["translation"])
        self.assertEqual(b.fixed_axis, (1.0, 0.0, 0.0))
        self.assertEqual(b.local_axis["z"], (0.0, 0.0, 1.0))
        self.assertEqual(b.external_parent, 7)
        self.assertEqual(b.ik["target_index"], 0)
        self.assertEqual(b.ik["loop_count"], 40)
        self.assertEqual(b.ik["links"][0]["has_limit"], False)
        self.assertEqual(b.ik["links"][1]["limit"]["min"], (-1.0, -1.0, -1.0))
        self.assertEqual(doc.display_frame_count, 1)
        self.assertEqual(doc.counts["joints"], 1)

    def test_optionals_before_bones_not_misread(self):
        """材质/贴图/sphere/toon 越界索引等不应把骨骼流读错位。"""
        data = build_pmx(
            textures=["a.png"],
            materials=[{"name": "M", "texture": 0, "sphere": 0, "toon_mode": 0, "toon_index": 0}],
            bones=[{"name": "センター", "position": (1, 2, 3), "parent": -1}],
            morphs=[],
        )
        doc = parse_pmx(data)
        self.assertEqual(doc.bones[0].position, (1.0, 2.0, 3.0))
        self.assertEqual(doc.materials[0].toon_index, 0)
        self.assertEqual(doc.materials[0].sphere_texture_index, 0)

    def test_errors(self):
        good = build_pmx(
            bones=[{"name": "センター", "position": (0, 8, 0), "parent": -1}],
            vertices=[{"p": (0, 0, 0), "wt": 0, "bones": [0]}],
            faces=[0, 0, 0],
            textures=["a.png"],
            materials=[{"name": "M", "texture": 0}],
            morphs=[{"name": "v", "type": "vertex", "entries": [(0, 1, 2, 3)]}],
            rigid_bodies=[{"name": "rb"}],
            joints=[{"name": "j", "type": 0}],
        )
        self.assertEqual(parse_pmx(good).counts["vertices"], 1)
        cases = []
        cases.append(b"not a pmx file at all, but long enough to read header")
        cases.append(b"PMX " + struct.pack("<f", 1.0) + b"\x08" + b"\x01\x00" + bytes([2, 1, 1, 2, 1, 2]))
        cases.append(good[:10])
        cases.append(good[:100])
        cases.append(good[: len(good) // 2])
        bad_header = bytearray(good)
        bad_header[8] = 7  # header size < 8
        cases.append(bytes(bad_header))
        bad_enc = bytearray(good)
        bad_enc[9] = 2  # encoding 2
        cases.append(bytes(bad_enc))
        bad_width = bytearray(good)
        bad_width[11] = 3  # vertex index width 3
        cases.append(bytes(bad_width))
        bad_weight = bytearray(good)
        # 找到第一个顶点的权重类型字节：header(17) + 4 段文本 + 顶点数(4) + 位置/法线/UV(32)
        offset = 17
        for _ in range(4):
            ln = struct.unpack_from("<i", bad_weight, offset)[0]
            offset += 4 + ln
        offset += 4 + 32
        bad_weight[offset] = 9
        cases.append(bytes(bad_weight))
        for bad in cases:
            with self.assertRaises(PmxError):
                parse_pmx(bad)
        with self.assertRaises(PmxError):
            parse_pmx(build_pmx(faces=[0, 1]))  # 面数不是 3 的倍数
        with self.assertRaises(PmxError):
            parse_pmx(build_pmx(faces=[0, 0, 9]))  # 面索引越界
        with self.assertRaises(PmxError):
            parse_pmx(build_pmx(morphs=[{"name": "x", "type": 77, "entries": []}]))
        # 巨大 count（坏文件）：顶点数量 0xFFFFFFFF
        huge = bytearray(good)
        # 找到顶点数位置：header(4+4+1+8) + 4 段文本 + 4
        offset = 17
        for _ in range(4):
            ln = struct.unpack_from("<i", huge, offset)[0]
            offset += 4 + ln
        struct.pack_into("<I", huge, offset, 0xFFFFFFFF)
        with self.assertRaises(PmxError):
            parse_pmx(bytes(huge))
        with self.assertRaises(PmxError):
            parse_pmx(b"PMX ")
        with self.assertRaises(TypeError):
            parse_pmx("not bytes")  # type: ignore[arg-type]

    def test_parse_file_errors(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "missing.pmx"
            with self.assertRaises(PmxError):
                pmxkit.parse_pmx_file(p)
            bad = Path(td) / "bad.pmx"
            bad.write_bytes(b"garbage" * 10)
            with self.assertRaises(PmxError):
                pmxkit.analyze(str(bad))

    def test_fuzz_survives(self):
        rng = random.Random(20261214)
        seeds = [
            build_pmx(
                encoding=0,
                widths={"vertex": 2, "texture": 1, "material": 1, "bone": 2, "morph": 2, "rigidBody": 2},
                vertices=[
                    {"p": (0, 0, 0), "wt": 0, "bones": [0]},
                    {"p": (1, 0, 0), "wt": 1, "bones": [0, 1]},
                    {"p": (0, 1, 0), "wt": 3, "bones": [0, 1]},
                ],
                faces=[0, 1, 2],
                textures=["a.png", "b.png"],
                materials=[{"name": "M", "texture": 0, "toon_mode": 0, "toon_index": 1}],
                bones=[
                    {"name": "センター", "name_en": "Center", "position": (0, 8, 0), "parent": -1},
                    {"name": "頭", "name_en": "Head", "position": (0, 16, 0), "parent": 0, "flags": 0x0022,
                     "ik": {"links": [{"bone": 0, "limit": None}]}},
                ],
                morphs=[
                    {"name": "v", "type": "vertex", "entries": [(0, 1, 2, 3)]},
                    {"name": "g", "type": "group", "entries": [(0, 1.0)]},
                    {"name": "m", "type": "material", "entries": [(0, 0, [0.1] * 28)]},
                ],
                display_frames=[{"name": "f", "elements": [("bone", 0), ("morph", 1)]}],
                rigid_bodies=[{"name": "rb", "bone": 1}],
                joints=[{"name": "j", "type": 0}],
            ),
            build_pmx(version=2.1, add_uv=1, textures=["x.png"], materials=[{"name": "M", "texture": 0}],
                      bones=[{"name": "センター", "position": (0, 8, 0), "parent": -1}],
                      vertices=[{"p": (0, 0, 0), "wt": 4, "bones": [0, 0, 0, 0],
                                 "weights": (1, 0, 0, 0), "add_uv": [1, 2, 3, 4]}],
                      faces=[0, 0, 0], joints=[{"name": "j"}, {"name": "j2"}], soft_body_count=1,
                      trailing=b"\x00\x01\x02\x03"),
        ]
        for _ in range(200):
            base = bytearray(seeds[rng.randrange(len(seeds))])
            op = rng.randrange(4)
            if op == 0 and len(base) > 1:
                base = base[: rng.randrange(len(base))]
            elif op == 1 and base:
                for _ in range(rng.randrange(1, 5)):
                    base[rng.randrange(len(base))] = rng.randrange(256)
            elif op == 2 and len(base) >= 8:
                pos = rng.randrange(len(base) - 4)
                base[pos:pos + 4] = rng.choice([b"\xff\xff\xff\xff", b"\x00\x00\x00\x00", b"\xff\xff\xff\x7f"])
            else:
                base += bytes(rng.randrange(256) for _ in range(rng.randrange(0, 20)))
            try:
                parse_pmx(bytes(base))
            except PmxError:
                pass
            except Exception as exc:  # noqa: BLE001 - fuzz 要求只允许 PmxError
                self.fail(f"fuzz 出现非 PmxError 异常：{type(exc).__name__}: {exc}")
        for _ in range(100):
            size = rng.randrange(0, 300)
            raw = bytes(rng.randrange(256) for _ in range(size))
            if size >= 4 and rng.random() < 0.6:
                raw = b"PMX " + raw[4:]
            try:
                parse_pmx(raw)
            except PmxError:
                pass
            except Exception as exc:  # noqa: BLE001
                self.fail(f"随机字节出现非 PmxError 异常：{type(exc).__name__}: {exc}")


# ══════════════════════════════ 2. 语义骨 ══════════════════════════════

class SemanticTests(unittest.TestCase):
    KEY6 = ("center", "upperBody", "neck", "head", "arm.L", "arm.R")

    def assert_key6(self, res, label=""):
        for sem_id in self.KEY6:
            self.assertIn(sem_id, res["map"], f"{label}: {sem_id} 未解析")
        self.assertEqual(res["stats"]["key_hits"], 6, label)

    def test_dictionary_metadata(self):
        self.assertEqual(semantic.BONE_SEMANTIC_COUNT, 72)
        self.assertEqual(semantic.BONE_TARGET_COUNT, 122)
        self.assertEqual(len(semantic.ALL_SEMANTIC_IDS), 122)
        self.assertEqual(tuple(semantic.KEY_SEMANTICS), self.KEY6)
        self.assertEqual(semantic.MMD_STANDARD_VERSION, "1.0.0")
        self.assertEqual(semantic.MMD_REFERENCE_HEIGHT, 20)
        self.assertEqual(len(set(semantic.ALL_SEMANTIC_IDS)), 122)
        for sem_id in ("center", "upperBody", "upperBody2", "neck", "head", "shoulder.L",
                       "shoulder.R", "arm.L", "arm.R", "leg.L", "leg.R"):
            self.assertIn(sem_id, semantic.SEMANTIC_FORMS)
        self.assertEqual(semantic.normalize_text("　Ｌ＿ＡＲＭ－０１ "), "larm01")
        s = semantic.split_bone_side("左腕")
        self.assertEqual((s.side, s.core), ("L", "腕"))
        s = semantic.split_bone_side("腕.L")
        self.assertEqual((s.side, s.core), ("L", "腕"))
        s = semantic.split_bone_side("L_Arm")
        self.assertEqual((s.side, s.core), ("L", "arm"))
        s = semantic.split_bone_side("RightElbow")
        self.assertEqual((s.side, s.core), ("R", "elbow"))
        s = semantic.split_bone_side("arm_left")
        self.assertEqual((s.side, s.core), ("L", "arm"))
        s = semantic.split_bone_side("肘部")
        self.assertEqual(s.side, None)
        s = semantic.split_bone_side("頭")
        self.assertEqual((s.side, s.core), (None, "頭"))
        self.assertEqual(semantic.split_bone_side("").side, None)
        self.assertEqual(semantic.confidence_tier(1.0), "high")
        self.assertEqual(semantic.confidence_tier(0.85), "high")
        self.assertEqual(semantic.confidence_tier(0.84), "medium")
        self.assertEqual(semantic.confidence_tier(0.6), "medium")
        self.assertEqual(semantic.confidence_tier(0.59), "low")
        self.assertEqual(semantic.confidence_tier(float("nan")), "low")

    def test_name_resolution_languages(self):
        cases = [
            ("日文标准名", JP_NAMES, None),
            ("英文名", EN_NAMES, None),
            ("简体中文名", CN_NAMES, None),
            ("罗马字名", ROMAJI_NAMES, None),
            (
                "全半角/大小写混写",
                {
                    "root": "全ての親", "center": "ｾﾝﾀｰ", "groove": "ＧＲＯＯＶＥ", "waist": "腰",
                    "lowerBody": "下半身", "upperBody": "上半身", "upperBody2": "上半身２",
                    "neck": "首", "head": "頭", "eyeL": "左目", "eyeR": "右目",
                    "shoulderL": "LeftShoulder", "shoulderR": "right shoulder",
                    "armL": "Arm.L", "armR": "arm_R", "elbowL": "ＬＥＦＴ＿ＥＬＢＯＷ",
                    "elbowR": "Right-Elbow", "wristL": "Wrist_L", "wristR": "right_wrist",
                    "handL": "左手先", "handR": "右手先", "legL": "左脚", "legR": "右脚",
                    "kneeL": "左膝", "kneeR": "右膝", "ankleL": "左脚踝", "ankleR": "右足首",
                    "toeL": "左脚尖", "toeR": "右つま先", "mouth": "口", "jaw": "あご",
                },
                None,
            ),
        ]
        for label, names, name_en in cases:
            doc = make_simple_doc(names, name_en)
            res = semantic.resolve_all(doc)
            self.assert_key6(res, label)
            self.assertTrue(res["map"]["center"]["index"] == 1, label)
            self.assertTrue(res["map"]["arm.L"]["index"] != res["map"]["arm.R"]["index"], label)
            self.assertNotEqual(res["map"]["center"]["via"], "structure", label)
            self.assertIn("wrist.L", res["map"])
            self.assertIn("wrist.R", res["map"])

    def test_name_en_only_falls_back_to_enfield(self):
        names = {key: f"bone_{i:02d}" for i, key in enumerate(JP_NAMES)}
        doc = make_simple_doc(names, EN_NAMES)
        res = semantic.resolve_all(doc)
        self.assert_key6(res, "enfield")
        self.assertEqual(res["map"]["center"]["via"], "enfield")
        self.assertEqual(res["map"]["head"]["via"], "enfield")
        self.assertEqual(res["map"]["arm.L"]["via"], "enfield")

    def test_geometry_side_for_unsided_names(self):
        names = dict(JP_NAMES)
        names.update({
            "armL": "腕", "armR": "腕2", "wristL": "手首", "wristR": "手首2",
            "legL": "足", "legR": "足2",
        })
        doc = make_simple_doc(names)
        res = semantic.resolve_all(doc)
        self.assertTrue(res["map"]["arm.L"]["index"] >= 0)
        self.assertTrue(res["map"]["wrist.R"]["index"] >= 0)
        self.assertEqual(res["map"]["arm.L"]["via"], "geometry-side")
        self.assertEqual(res["map"]["wrist.L"]["index"], 17)
        self.assertEqual(res["map"]["wrist.R"]["index"], 18)

    def test_derived_guard_and_fuzzy(self):
        names = dict(JP_NAMES)
        names.update({
            "head": "頭先", "wristL": "手捩", "wristR": "手捩2",
            "upperBody": "上半身2", "upperBody2": "上半身3",
        })
        doc = make_simple_doc(names)
        res = semantic.resolve_all(doc, structural=False, fuzzy=True)
        self.assertNotIn("head", res["map"])
        self.assertNotIn("wrist.L", res["map"])
        self.assertIn("wristTwist.L", res["map"])
        self.assertEqual(res["map"]["upperBody2"]["index"], 5)
        self.assertEqual(res["map"]["upperBody3"]["index"], 6)
        self.assertNotIn("upperBody", res["map"])
        res_struct = semantic.resolve_all(doc)
        self.assertEqual(res_struct["map"]["head"]["index"], 8)
        self.assertEqual(res_struct["map"]["head"]["via"], "structure")

    def test_structural_fallback_gibberish(self):
        names = {key: f"bone_{i:02d}" for i, key in enumerate(JP_NAMES)}
        doc = make_simple_doc(names)
        res = semantic.resolve_all(doc)
        self.assert_key6(res, "gibberish")
        self.assertEqual(res["map"]["center"]["via"], "structure")
        self.assertEqual(res["map"]["head"]["rule"], "eye-pair-parent")
        self.assertEqual(res["map"]["neck"]["index"], doc.bones[res["map"]["head"]["index"]].parent_index)
        self.assertGreater(doc.bones[res["map"]["arm.L"]["index"]].position[0], 0)
        self.assertLess(doc.bones[res["map"]["arm.R"]["index"]].position[0], 0)
        self.assertNotEqual(res["map"]["arm.L"]["index"], res["map"]["arm.R"]["index"])
        self.assertGreater(
            doc.bones[res["map"]["elbow.L"]["index"]].position[1],
            doc.bones[res["map"]["wrist.L"]["index"]].position[1],
        )
        self.assertLess(
            doc.bones[res["map"]["knee.L"]["index"]].position[1],
            doc.bones[res["map"]["leg.L"]["index"]].position[1],
        )
        self.assertLess(
            doc.bones[res["map"]["ankle.L"]["index"]].position[1],
            doc.bones[res["map"]["knee.L"]["index"]].position[1],
        )
        self.assertEqual(res["map"]["lowerBody"]["index"], 4)
        self.assertGreater(doc.bones[res["map"]["eye.L"]["index"]].position[0], 0)
        self.assertTrue(0.5 <= res["map"]["center"]["confidence"] <= 0.85)
        self.assertNotEqual(res["map"]["upperBody"]["index"], res["map"]["center"]["index"])
        self.assertNotEqual(res["map"]["upperBody"]["index"], res["map"]["head"]["index"])
        self.assertEqual(res["stats"]["key_hits"], 6)

    def test_q_version_scaled_skeleton_still_resolves(self):
        doc = make_simple_doc({key: f"b{i}" for i, key in enumerate(JP_NAMES)})
        # 压扁骨骼坐标（Q 版比例）
        for bone in doc.bones:
            bone.position = (bone.position[0] * 0.55, bone.position[1] * 0.45, bone.position[2] * 0.55)
        res = semantic.resolve_all(doc)
        self.assertEqual(res["stats"]["key_hits"], 6)

    def test_minimal_8_bones_and_prop_guard(self):
        minimal = SimpleNamespace(
            bones=[
                SimpleNamespace(name="b0", name_en="", position=(0, 0, 0), parent_index=-1),
                SimpleNamespace(name="b1", name_en="", position=(0, 8, 0), parent_index=0),
                SimpleNamespace(name="b2", name_en="", position=(0, 12, 0), parent_index=1),
                SimpleNamespace(name="b3", name_en="", position=(0, 15, 0), parent_index=2),
                SimpleNamespace(name="b4", name_en="", position=(0.4, 16.5, -0.5), parent_index=3),
                SimpleNamespace(name="b5", name_en="", position=(-0.4, 16.5, -0.5), parent_index=3),
                SimpleNamespace(name="b6", name_en="", position=(2, 13, 0), parent_index=2),
                SimpleNamespace(name="b7", name_en="", position=(-2, 13, 0), parent_index=2),
            ],
            positions=[0, 17, 0, 0, 0, 0, 2, 13, 0],
            vertex_count=3,
            faces=[0, 1, 2],
        )
        res = semantic.resolve_all(minimal)
        self.assertIn("center", res["map"])
        self.assertIn("head", res["map"])
        self.assertGreaterEqual(res["stats"]["key_hits"], 5)
        prop = SimpleNamespace(
            bones=[
                SimpleNamespace(name="b0", name_en="", position=(0, 0, 0), parent_index=-1),
                SimpleNamespace(name="b1", name_en="", position=(0, 1, 0), parent_index=0),
            ],
            positions=[0, 0, 0, 0, 1, 0],
            vertex_count=2,
            faces=[],
        )
        res_prop = semantic.resolve_all(prop)
        self.assertEqual(res_prop["stats"]["key_hits"], 0)
        self.assertNotIn("head", res_prop["map"])
        self.assertEqual(len(res_prop["unresolved"]), 122)

    def test_empty_model(self):
        doc = SimpleNamespace(bones=[], positions=[], vertex_count=0, faces=[])
        res = semantic.resolve_all(doc)
        self.assertEqual(res["stats"]["resolved"], 0)
        self.assertEqual(res["stats"]["key_hits"], 0)
        self.assertEqual(len(res["unresolved"]), 122)
        info = semantic.get_standard_info(doc, res)
        self.assertEqual(info["height"], semantic.MMD_REFERENCE_HEIGHT)
        self.assertEqual(info["model_scale"], 1.0)

    def test_mesh_height_ignores_unreferenced_vertices(self):
        positions = [0, 0, 0, 1, 10, 0, 0, 10, 0, 0, 100, 0]  # 第 4 个顶点未被面引用
        doc = make_simple_doc(JP_NAMES, positions=positions, faces=[0, 1, 2])
        res = semantic.resolve_all(doc)
        # 面只引用 0/1/2：y 0..10 → 高度 10；骨骼包围盒 0..17.6 不应作为 height
        self.assertAlmostEqual(semantic.get_standard_info(doc, res)["height"], 10.0, places=6)
        self.assertAlmostEqual(res["structure"].mesh_height, 10.0, places=6)

    def test_parse_semantic_id_and_semantic_id(self):
        parsed = semantic.parse_semantic_id("arm.R")
        self.assertEqual((parsed["base_id"], parsed["side"]), ("arm", "R"))
        self.assertIsNone(semantic.parse_semantic_id("nope.L"))
        self.assertEqual(semantic.semantic_id("arm", "L"), "arm.L")
        self.assertEqual(semantic.semantic_id("center"), "center")


# ══════════════════════════════ 3. 语义表情组 ══════════════════════════════

def _m(name, name_en="", panel="other", mtype="vertex", data=None):
    return SimpleNamespace(
        name=name, name_en=name_en, panel_name=panel, type_name=mtype, data=data or {},
    )


def make_expression_doc():
    morphs = [
        _m("まばたき", panel="eye"),                                                # 0
        _m("まばたき", "blink", panel="eye", mtype="group", data={"indices": [0], "weights": [1.0]}),  # 1
        _m("ウィンク右", panel="eye"),                                              # 2
        _m("あ", panel="mouth"),                                                    # 3
        _m("い", panel="mouth"),                                                    # 4
        _m("う", panel="mouth"),                                                    # 5
        _m("え", panel="mouth"),                                                    # 6
        _m("お", panel="mouth"),                                                    # 7
        _m("照れ", panel="other"),                                                  # 8
        _m("照れ消", panel="other", mtype="material"),                              # 9
        _m("髪影消", panel="other", mtype="material"),                              # 10
        _m("笑い", panel="eye"),                                                    # 11
        _m("怒り", panel="eye"),                                                    # 12
        _m("悲しむ", panel="eye"),                                                  # 13
        _m("びっくり", panel="eye"),                                                # 14
        _m("涙", panel="other"),                                                    # 15
        _m("汗", panel="other"),                                                    # 16
        _m("blink", "Blink", panel="eye"),                                          # 17
        _m("Smile", panel="eye"),                                                   # 18
        _m("眨眼", panel="eye"),                                                    # 19
        _m("脸红", panel="other"),                                                  # 20
        _m("eye", panel="eye"),                                                     # 21
        _m("ジト目", panel="eye"),                                                  # 22
        _m("Eye_Tired", panel="eye"),                                               # 23
        _m("表情1", panel="other", mtype="group", data={"indices": [0], "weights": [1.0]}),  # 24
        _m("cycle", panel="other", mtype="group", data={"indices": [25], "weights": [1.0]}),  # 25
        _m("あ２", panel="mouth"),                                                  # 26
        _m("ｳｨﾝｸ２右", panel="eye"),                                              # 27
        _m("全黒モード", panel="other", mtype="material"),                          # 28
        _m("blush off", panel="other", mtype="material"),                           # 29
        _m("a", panel="mouth"),                                                     # 30
        _m("eyeclose", panel="eye"),                                                # 31
        _m("口パク", panel="mouth"),                                                # 32
    ]
    return SimpleNamespace(morphs=morphs)


class ExpressionTests(unittest.TestCase):
    def setUp(self):
        self.doc = make_expression_doc()
        self.res = morph.resolve_expressions(self.doc)

    def per_morph(self, name):
        for item in self.res["per_morph"]:
            if item["name"] == name:
                return item
        raise AssertionError(name)

    def test_groups_and_details(self):
        res = self.res
        self.assertEqual(len(morph.EXPRESSION_GROUPS), 21)
        self.assertGreaterEqual(len(res["semantic"]["blink"]), 5)
        self.assertEqual(res["semantic"]["wink.R"], [2, 27])
        self.assertGreaterEqual(len(res["semantic"]["mouth.a"]), 3)
        self.assertEqual(len(res["semantic"]["mouth.i"]), 1)
        self.assertEqual(len(res["semantic"]["mouth.o"]), 1)
        self.assertTrue(any(e["name"] == "口パク" for e in res["detail"]["mouth"]))
        self.assertGreaterEqual(len(res["semantic"]["blush"]), 4)
        self.assertTrue(any(e["name"] == "照れ" and e["type"] == "vertex" for e in res["detail"]["blush"]))
        self.assertTrue(any(
            e["name"] == "照れ消" and e["type"] == "material" and e["inverse"]
            for e in res["detail"]["blush"]
        ))
        self.assertTrue(any(self.doc.morphs[i].name == "涙" for i in res["semantic"]["tear"]))
        self.assertTrue(any(self.doc.morphs[i].name == "汗" for i in res["semantic"]["sweat"]))
        self.assertGreaterEqual(len(res["semantic"]["shadow"]), 2)
        self.assertGreaterEqual(len(res["semantic"]["smile"]), 2)
        self.assertGreaterEqual(len(res["semantic"]["angry"]), 2)
        self.assertGreaterEqual(len(res["semantic"]["sad"]), 1)
        self.assertGreaterEqual(len(res["semantic"]["surprise"]), 1)
        self.assertIn(24, res["semantic"]["blink"])  # 表情1 递归继承
        self.assertEqual(self.per_morph("cycle")["groups"], [])
        self.assertEqual(self.per_morph("Eye_Tired")["groups"], [])
        self.assertEqual(self.per_morph("ジト目")["groups"][0]["group"], "angry")
        self.assertIn(21, res["semantic"]["blink"])  # 别名 eye → blink
        self.assertNotIn("blink", res["unresolved"])
        for sem_id, indices in res["semantic"].items():
            for i in indices:
                self.assertTrue(0 <= i < len(self.doc.morphs), sem_id)
        for detail_list in res["detail"].values():
            for e in detail_list:
                self.assertGreater(e["score"], 0)
                self.assertLessEqual(e["score"], 1)
                self.assertEqual(e["tier"], semantic.confidence_tier(e["score"]))

    def test_collapse_to_spec_groups(self):
        baked = morph.collapse_to_spec_groups(self.res)
        self.assertEqual(tuple(baked["groups"].keys()), morph.NINE_GROUPS)
        self.assertEqual(baked["version"], 1)
        self.assertEqual(baked["groups"]["blink"][0], 0)  # まばたき 顶点（别名 1.0，稳定排序）
        self.assertIn(1, baked["groups"]["blink"])
        self.assertIn(2, baked["groups"]["blink"])  # wink.R 并入 blink
        self.assertIn(27, baked["groups"]["blink"])
        self.assertIn(3, baked["groups"]["mouth"])
        self.assertIn(32, baked["groups"]["mouth"])
        self.assertEqual(baked["confidence"]["blink"], "high")
        self.assertEqual(baked["confidence"]["blush"], "high")
        self.assertEqual(baked["unresolved"], [])
        for group, indices in baked["groups"].items():
            for i in indices:
                key = str(i)
                self.assertIn(key, baked["types"], group)
                self.assertIn(baked["types"][key], ("group", "vertex", "bone", "uv", "material", "flip", "impulse"))
        # 类型取 PMX morph 类型（小写）；照れ消 是材质 morph
        blush_idx = baked["groups"]["blush"]
        self.assertIn("9", map(str, blush_idx))
        self.assertEqual(baked["types"]["9"], "material")
        self.assertEqual(baked["types"]["1"], "group")

    def test_empty_model(self):
        empty = SimpleNamespace(morphs=[])
        res = morph.resolve_expressions(empty)
        self.assertEqual(res["semantic"]["blink"], [])
        self.assertEqual(len(res["unresolved"]), 21)
        baked = morph.collapse_to_spec_groups(res)
        self.assertEqual(baked["unresolved"], list(morph.NINE_GROUPS))
        self.assertEqual(baked["groups"]["blink"], [])

    def test_morph_vowels_and_heuristics(self):
        doc = SimpleNamespace(morphs=[
            _m("あ3", panel="mouth"), _m("A", panel="mouth"), _m("ん2", panel="mouth"),
            _m("いつも笑顔", panel="other", mtype="material"),
            _m("shadow2", panel="other", mtype="material"),
            _m("口角下", panel="mouth"),
        ])
        res = morph.resolve_expressions(doc)
        # 'あ3' 不在别名表里 → 口型元音正则（vowel 档）
        self.assertEqual(res["semantic"]["mouth.a"][0], 0)
        self.assertEqual(res["detail"]["mouth.a"][0]["via"], "vowel")
        self.assertEqual(res["semantic"]["mouth.n"][0], 2)


# ══════════════════════════════ 4. 贴图 ══════════════════════════════

class TextureTests(unittest.TestCase):
    def test_header_only_dimensions(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = {
                "a.png": png_header_only(4096, 2048),
                "b.jpg": jpeg_header_only(640, 480),
                "c.bmp": bmp_header_only(320, 240),
                "d.tga": tga_header_only(64, 32),
                "e.dds": b"DDS " + bytes(124),
                "f.webp": b"RIFF\x00\x00\x00\x00WEBP",
                "g.png": b"\x89PNG\r\n\x1a\n" + bytes(3),
            }
            for name, data in files.items():
                (root / name).write_bytes(data)
            self.assertEqual(textures.probe_image_dimensions(root / "a.png"), ("png", 4096, 2048))
            self.assertEqual(textures.probe_image_dimensions(root / "b.jpg"), ("jpeg", 640, 480))
            self.assertEqual(textures.probe_image_dimensions(root / "c.bmp"), ("bmp", 320, 240))
            self.assertEqual(textures.probe_image_dimensions(root / "d.tga"), ("tga", 64, 32))
            self.assertEqual(textures.probe_image_dimensions(root / "e.dds"), ("dds", None, None))
            self.assertEqual(textures.probe_image_dimensions(root / "f.webp")[1:], (None, None))
            self.assertEqual(textures.probe_image_dimensions(root / "g.png")[1:], (None, None))
            self.assertEqual(textures.probe_image_dimensions(root / "nope.png")[0], "unreadable")
            # 扩展名是 .spa/.sph 但内容是 PNG 也要能识别（按魔数）
            (root / "s.spa").write_bytes(png_header_only(32, 16))
            self.assertEqual(textures.probe_image_dimensions(root / "s.spa"), ("png", 32, 16))

    def test_resolve_texture_case_insensitive(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "Sub").mkdir()
            (root / "Sub" / "File.PNG").write_bytes(png_header_only(8, 8))
            resolved, mismatch = textures.resolve_texture_file(root, "sub\\file.png")
            self.assertIsNotNone(resolved)
            self.assertTrue(mismatch)
            self.assertEqual(resolved.name, "File.PNG")
            resolved2, mismatch2 = textures.resolve_texture_file(root, "Sub/File.PNG")
            self.assertIsNotNone(resolved2)
            self.assertFalse(mismatch2)
            self.assertEqual(textures.resolve_texture_file(root, "sub/missing.png"), (None, False))
            self.assertEqual(textures.resolve_texture_file(root, ""), (None, False))

    def test_tga_to_png(self):
        pixels = [
            (255, 0, 0), (0, 255, 0),
            (0, 0, 255), (255, 255, 255),
        ]
        for rle in (False, True):
            for top in (True, False):
                tga = make_tga(2, 2, pixels, rle=rle, top_origin=top)
                png = textures.tga_to_png_bytes(tga)
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(png[16:24], struct.pack(">II", 2, 2))
                # 解 IDAT 校验像素（首行应始终是原图第 0 行）
                pos = 8
                idat = b""
                while pos < len(png):
                    length = int.from_bytes(png[pos:pos + 4], "big")
                    tag = png[pos + 4:pos + 8]
                    if tag == b"IDAT":
                        idat += png[pos + 8:pos + 8 + length]
                    pos += 12 + length
                raw = zlib.decompress(idat)
                self.assertEqual(raw[0], 0)
                self.assertEqual(raw[1:9], bytes([255, 0, 0, 255, 0, 255, 0, 255]))
                self.assertEqual(raw[9], 0)
                self.assertEqual(raw[10:18], bytes([0, 0, 255, 255, 255, 255, 255, 255]))
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "x.tga"
            dst = Path(td) / "out" / "x.png"
            src.write_bytes(make_tga(2, 2, pixels))
            written = textures.convert_tga_to_png(src, dst)
            self.assertTrue(dst.is_file())
            self.assertEqual(dst.stat().st_size, written)
            self.assertEqual(textures.probe_image_dimensions(dst), ("png", 2, 2))
        with self.assertRaises(ValueError):
            textures.tga_to_png_bytes(b"short")

    def test_scan_missing_oversize_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "ok.png").write_bytes(png_header_only(4096, 1024))
            (root / "big.bmp").write_bytes(bmp_header_only(1024, 3000))
            (root / "d.dds").write_bytes(b"DDS " + bytes(124))
            doc = SimpleNamespace(
                textures=["ok.png", "missing.png", "big.bmp", "d.dds"],
                materials=[
                    SimpleNamespace(index=0, name="M0", name_en="", texture_index=0, flags=0,
                                    diffuse=(0.1, 0.2, 0.3, 1.0)),
                    SimpleNamespace(index=1, name="M1", name_en="", texture_index=1, flags=0,
                                    diffuse=(0.4, 0.5, 0.6, 1.0)),
                    SimpleNamespace(index=2, name="M2", name_en="", texture_index=2, flags=0,
                                    diffuse=(0.7, 0.8, 0.9, 1.0)),
                    SimpleNamespace(index=3, name="M3", name_en="", texture_index=3, flags=0,
                                    diffuse=(0.2, 0.2, 0.2, 1.0)),
                    SimpleNamespace(index=4, name="M4", name_en="", texture_index=99, flags=0,
                                    diffuse=(0.3, 0.3, 0.3, 1.0)),
                    SimpleNamespace(index=5, name="M5", name_en="", texture_index=-1, flags=0,
                                    diffuse=(0.3, 0.3, 0.3, 1.0)),
                ],
            )
            warnings, errors = [], []
            info = textures.scan_textures(doc, root, warnings, errors)
            t = info["textures"]
            self.assertEqual(t["used"], 4)
            self.assertEqual(t["loaded"], 3)
            self.assertEqual(t["missing"], ["missing.png"])
            self.assertEqual(t["converted"], 0)
            self.assertEqual(t["bytesBefore"], t["bytesAfter"])
            self.assertEqual(t["bytesBefore"], len(png_header_only(4096, 1024)) + len(bmp_header_only(1024, 3000)) + len(b"DDS " + bytes(124)))
            self.assertEqual(t["bytesDecoded"], (4096 * 1024 + 1024 * 3000) * 4)
            self.assertEqual(t["oversize"], [
                {"path": "ok.png", "w": 4096, "h": 1024},
                {"path": "big.bmp", "w": 1024, "h": 3000},
            ])
            self.assertFalse(any("128 MB" in w for w in warnings))
            self.assertTrue(any("DDS" in w for w in warnings))
            self.assertTrue(any("missing.png" in e for e in errors))
            self.assertEqual(info["texturePaths"], ["ok.png", "missing.png", "big.bmp", "d.dds"])
            self.assertEqual(info["fallbackIndices"], {1, 3, 99})
            self.assertTrue(any("越界" in w for w in warnings))

    def test_scan_budget_warning(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 用假 PNG 头声明 8192x8192（256MB），触发 128MB 预算告警
            (root / "huge.png").write_bytes(png_header_only(8192, 8192))
            doc = SimpleNamespace(
                textures=["huge.png"],
                materials=[SimpleNamespace(index=0, name="M", name_en="", texture_index=0, flags=0,
                                           diffuse=(1, 1, 1, 1))],
            )
            warnings, errors = [], []
            info = textures.scan_textures(doc, root, warnings, errors)
            self.assertEqual(info["textures"]["bytesDecoded"], 8192 * 8192 * 4)
            self.assertTrue(any("128 MB" in w for w in warnings))



# ══════════════════════════════ 5. 烘焙 / analyze ══════════════════════════════

class BakeTests(unittest.TestCase):
    def test_bake_rig_low_confidence_goes_unresolved(self):
        res = semantic.resolve_all(make_simple_doc(FIXTURE_NAMES))
        warnings = []
        rig = bake.bake_rig(res, warnings)
        self.assertEqual(rig["version"], 1)
        self.assertEqual(len(rig["bones"]), 122)
        self.assertEqual(rig["normalizedAmplitudes"], {"breath": 0.002, "sway": 0.0035, "headBob": 0.001})
        self.assertAlmostEqual(rig["modelHeight"], 17.4, places=3)
        self.assertEqual(rig["bones"]["center"], 1)
        # 标准模板里 mouth/jaw 走结构回退，confidence=0.4 → low → 不进 bones/unresolved
        for sem_id in ("mouth", "jaw"):
            self.assertEqual(rig["bones"][sem_id], -1)
            self.assertIn(sem_id, rig["unresolved"])
            self.assertEqual(rig["confidence"][sem_id], "low")
        self.assertTrue(any("低置信度骨映射 mouth" in w for w in warnings))
        # 未解析的不在 confidence 里
        for sem_id in ("center2", "upperBody3"):
            self.assertEqual(rig["bones"][sem_id], -1)
            self.assertNotIn(sem_id, rig["confidence"])
            self.assertIn(sem_id, rig["unresolved"])
        for sem_id, index in rig["bones"].items():
            if index >= 0:
                self.assertIn(sem_id, rig["confidence"])
                self.assertNotEqual(rig["confidence"][sem_id], "low")

    def test_materials_rules_and_fallback(self):
        materials = [
            SimpleNamespace(index=0, name="Opaque", name_en="", diffuse=(0.5, 0.4, 0.3, 1.0), flags=0, texture_index=0),
            SimpleNamespace(index=1, name="Hair_Shadow_mtr", name_en="", diffuse=(0.2, 0.2, 0.2, 0.4), flags=0, texture_index=0),
            SimpleNamespace(index=2, name="影", name_en="", diffuse=(0.1, 0.1, 0.1, 0.0), flags=0, texture_index=-1),
            SimpleNamespace(index=3, name="FlagThing", name_en="", diffuse=(1, 1, 1, 1.0), flags=0x20, texture_index=2),
            SimpleNamespace(index=4, name="TinyAlpha", name_en="", diffuse=(0.3, 0.3, 0.3, 0.004), flags=0, texture_index=-1),
        ]
        model = SimpleNamespace(materials=materials)
        tex_info = {
            "entries": {},
            "fallbackIndices": {0, 1},
        }
        warnings, errors = [], []
        baked = bake.bake_materials(model, tex_info, warnings, errors)
        self.assertEqual(baked["version"], 1)
        items = {i["index"]: i for i in baked["items"]}
        self.assertEqual(items[0]["transparent"], False)
        self.assertEqual(items[0]["depthHint"], "opaque")
        self.assertEqual(items[0]["fallbackColor"], [0.5, 0.4, 0.3])
        self.assertNotIn("reason", items[0])
        self.assertEqual(items[1]["alpha"], 0.4)
        self.assertEqual(items[1]["transparent"], True)
        self.assertEqual(items[1]["depthHint"], "transparent")
        self.assertEqual(items[1]["fallbackColor"], [0.2, 0.2, 0.2])
        self.assertEqual(items[2]["hiddenByDefault"], True)
        self.assertEqual(items[2]["transparent"], False)
        self.assertEqual(items[2]["reason"], "alpha<=0.004")
        self.assertEqual(items[2]["depthHint"], "opaque")
        self.assertEqual(items[3]["transparent"], True)
        self.assertNotIn("fallbackColor", items[3])
        self.assertEqual(items[4]["hiddenByDefault"], True)
        self.assertEqual(baked["hidePatterns"], ["影", "shadow"])
        self.assertEqual(baked["matchedHidden"], 2)  # 影 + Hair_Shadow_mtr
        self.assertTrue(any("半透明桶" in w for w in warnings))

    def test_idle_tracks_closure_and_normalization(self):
        rig = {
            "modelHeight": 20.0,
            "normalizedAmplitudes": bake.NORMALIZED_AMPLITUDES,
        }
        warnings = []
        idle = bake.bake_idle(rig, warnings)
        self.assertEqual(idle["version"], 1)
        self.assertEqual(idle["fps"], 30)
        self.assertTrue(idle["loop"])
        self.assertEqual(idle["durationSec"], 4.0)
        self.assertTrue(idle["firstFrameClosesLoop"])
        self.assertEqual(idle["boneTracks"].__len__(), 6)
        pairs = {(t["bone"], t["channel"]) for t in idle["boneTracks"]}
        self.assertEqual(pairs, {
            ("center", "translation"), ("center", "rotation"),
            ("upperBody", "translation"), ("upperBody", "rotation"),
            ("head", "translation"), ("head", "rotation"),
        })
        for track in idle["boneTracks"]:
            keys = track["keys"]
            self.assertGreater(len(keys), 10)
            self.assertEqual(keys[0][0], 0.0)
            self.assertEqual(keys[-1][0], 4.0)
            for a, b in zip(keys[0][1:], keys[-1][1:]):
                self.assertLess(abs(a - b), 1e-3)
            if track["channel"] == "rotation":
                for key in keys:
                    q = key[1:]
                    self.assertAlmostEqual(math.sqrt(sum(v * v for v in q)), 1.0, places=5)
        center_t = next(t for t in idle["boneTracks"] if t["bone"] == "center" and t["channel"] == "translation")
        xs = [k[1] for k in center_t["keys"]]
        ys = [k[2] for k in center_t["keys"]]
        self.assertAlmostEqual(max(abs(v) for v in ys), 0.002 * 20.0, places=4)
        self.assertAlmostEqual(max(abs(v) for v in xs), 0.0035 * 20.0, places=4)
        head_t = next(t for t in idle["boneTracks"] if t["bone"] == "head" and t["channel"] == "translation")
        self.assertAlmostEqual(max(abs(k[2]) for k in head_t["keys"]), 0.001 * 20.0, places=4)
        self.assertEqual(idle["morphTracks"][0]["morph"], "blink")
        keys = idle["morphTracks"][0]["keys"]
        self.assertEqual(keys[0], [0.0, 0.0])
        self.assertEqual(keys[-1], [4.0, 0.0])
        self.assertTrue(any(k[1] == 1.0 for k in keys))
        self.assertEqual(warnings, [])

    def test_idle_loop_false_when_not_closed(self):
        rig = {"modelHeight": 20.0, "normalizedAmplitudes": bake.NORMALIZED_AMPLITUDES}
        warnings = []
        idle = bake.bake_idle(rig, warnings)
        # 人为把某条轨的末帧改掉，验证 _loop_gap 检测（只测内部工具口径）
        idle["boneTracks"][0]["keys"][-1][2] = 1.0
        gap = bake._loop_gap(idle["boneTracks"], idle["morphTracks"])
        self.assertGreater(gap, 1e-3)


class AnalyzeTests(unittest.TestCase):
    def _make_fixture(self, root: Path, *, missing_texture: bool = True, bad_ref_case: bool = False):
        (root / "tex").mkdir(exist_ok=True)
        (root / "tex" / "a.png").write_bytes(tiny_png(4, 4))
        ref_a = "TEX/A.PNG" if bad_ref_case else "tex\\a.png"
        textures_list = [ref_a, "tex\\missing.png"] if missing_texture else [ref_a]
        materials = [
            {"name": "MatA", "name_en": "MatAEN", "diffuse": (0.2, 0.3, 0.4, 1.0), "texture": 0},
        ]
        if missing_texture:
            materials.append(
                {"name": "MatMissing", "name_en": "MatMissingEN", "diffuse": (0.6, 0.7, 0.8, 0.5),
                 "texture": 1, "flags": 0x0F}
            )
        morphs = [
            {"name": "まばたき", "name_en": "blink", "panel": "eye", "type": "vertex",
             "entries": [(0, 0, 0.01, 0)]},
            {"name": "あ", "name_en": "", "panel": "mouth", "type": "vertex", "entries": [(1, 0, 0.01, 0)]},
            {"name": "照れ", "name_en": "", "panel": "other", "type": "vertex", "entries": [(2, 0.02, 0, 0)]},
        ]
        vertices = [
            {"p": p, "wt": 0, "bones": [0]} for p in SKELETON_VERTICES
        ]
        fixture_en = dict(EN_NAMES)
        fixture_en.update({"mouth": "", "jaw": ""})
        return build_pmx(
            name="fixture", encoding=1,
            vertices=vertices, faces=SKELETON_FACES,
            textures=textures_list, materials=materials,
            bones=make_bone_dicts(FIXTURE_NAMES, fixture_en),
            morphs=morphs,
            rigid_bodies=[{"name": "rb0", "bone": 1}],
            joints=[{"name": "j0", "type": 0, "rigid_a": 0, "rigid_b": 0}],
        )

    def test_analyze_contract_and_shapes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = self._make_fixture(root)
            pmx_path = root / "fixture.pmx"
            pmx_path.write_bytes(data)
            result = pmxkit.analyze(str(pmx_path))
            for key in ("counts", "textures", "rig", "expressions", "materials", "idle", "warnings", "errors"):
                self.assertIn(key, result)
            self.assertEqual(result["counts"], {
                "vertices": len(SKELETON_VERTICES), "triangles": len(SKELETON_FACES) // 3,
                "materials": 2, "bones": len(SKELETON_TEMPLATE), "morphs": 3,
                "rigidBodies": 1, "joints": 1,
            })
            # 贴图统计
            tex = result["textures"]
            self.assertEqual(tex["used"], 2)
            self.assertEqual(tex["loaded"], 1)
            self.assertEqual(tex["missing"], ["tex\\missing.png"])
            self.assertEqual(tex["converted"], 0)
            self.assertEqual(tex["bytesAfter"], tex["bytesBefore"])
            self.assertEqual(tex["bytesDecoded"], 4 * 4 * 4)
            self.assertEqual(tex["oversize"], [])
            self.assertEqual(result["texturePaths"], ["tex\\a.png", "tex\\missing.png"])
            self.assertEqual(len(result["textureResolved"]), 1)
            self.assertTrue(result["textureResolved"]["tex\\a.png"].endswith("a.png"))
            self.assertTrue(any("missing.png" in e for e in result["errors"]))
            # rig
            rig = result["rig"]
            self.assertEqual(rig["version"], 1)
            self.assertEqual(len(rig["bones"]), 122)
            self.assertEqual(rig["bones"]["center"], 1)
            self.assertEqual(rig["bones"]["head"], 8)
            self.assertEqual(rig["bones"]["arm.L"], 13)
            self.assertEqual(rig["bones"]["arm.R"], 14)
            self.assertAlmostEqual(rig["modelHeight"], 17.4, places=3)
            for sem_id in ("mouth", "jaw"):
                self.assertEqual(rig["bones"][sem_id], -1)
                self.assertIn(sem_id, rig["unresolved"])
            # expressions: 9 组
            exp = result["expressions"]
            self.assertEqual(tuple(exp["groups"].keys()), morph.NINE_GROUPS)
            self.assertEqual(exp["groups"]["blink"], [0])
            self.assertEqual(exp["groups"]["mouth"], [1])
            self.assertEqual(exp["groups"]["blush"], [2])
            self.assertEqual(exp["types"], {"0": "vertex", "1": "vertex", "2": "vertex"})
            self.assertEqual(exp["confidence"]["blink"], "high")
            self.assertEqual(exp["confidence"]["blush"], "high")
            self.assertEqual(exp["unresolved"], ["smile", "angry", "sad", "tear", "sweat", "shadow"])
            # materials
            mats = result["materials"]
            self.assertEqual(len(mats["items"]), 2)
            first, second = mats["items"]
            self.assertEqual(first["name"], "MatA")
            self.assertEqual(first["depthHint"], "opaque")
            self.assertNotIn("fallbackColor", first)
            self.assertTrue(second["transparent"])
            self.assertEqual(second["depthHint"], "transparent")
            self.assertEqual(second["alpha"], 0.5)
            self.assertEqual(second["fallbackColor"], [0.6, 0.7, 0.8])
            self.assertFalse(second["hiddenByDefault"])
            # idle
            idle = result["idle"]
            self.assertTrue(idle["loop"])
            self.assertTrue(idle["firstFrameClosesLoop"])
            self.assertEqual(idle["durationSec"], 4.0)
            self.assertEqual(len(idle["boneTracks"]), 6)
            self.assertEqual(idle["morphTracks"][0]["morph"], "blink")
            self.assertIs(result["sdef"], False)
            json.dumps(result, ensure_ascii=False)

    def test_analyze_case_insensitive_and_warning(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = self._make_fixture(root, missing_texture=False, bad_ref_case=True)
            pmx_path = root / "fixture.pmx"
            pmx_path.write_bytes(data)
            result = pmxkit.analyze(pmx_path)
            self.assertEqual(result["textures"]["loaded"], 1)
            self.assertEqual(result["textures"]["missing"], [])
            self.assertTrue(any("大小写不一致" in w for w in result["warnings"]))
            self.assertEqual(result["texturePaths"], ["TEX/A.PNG"])
            self.assertTrue(result["textureResolved"]["TEX/A.PNG"].endswith("a.png"))
            # 不因大小写不一致而加 fallbackColor
            self.assertNotIn("fallbackColor", result["materials"]["items"][0])

    def test_list_textures_and_texture_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = self._make_fixture(root, missing_texture=False)
            pmx_path = root / "fixture.pmx"
            pmx_path.write_bytes(data)
            self.assertEqual(pmxkit.list_textures(pmx_path), ["tex\\a.png"])
            files = pmxkit.texture_files(pmx_path)
            self.assertEqual(list(files), ["tex\\a.png"])
            self.assertTrue(files["tex\\a.png"].endswith("a.png"))


if __name__ == "__main__":
    unittest.main()
