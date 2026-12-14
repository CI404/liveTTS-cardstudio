"""PMX 2.0 / 2.1 二进制解析（纯标准库）。

只做「分析/烘焙」需要的解析：模型名、顶点、面、贴图、材质、骨骼、morph、
显示枠（跳过并计数）、刚体、关节；PMX 2.1 的软体只读数量后跳过。

设计要点
--------
- 张量/偏移数据用 ``array.array`` 存，避免几十万个 Python 对象；整体内存与文件大小同阶。
- 所有索引宽度都从文件头 globals 动态读取（1/2/4 字节），**不写死**。
- 所有越界/截断/非法值都抛 :class:`PmxError`（带节名/偏移），不抛裸 ``struct.error``。
- PMX 2.1 与 2.0 的差异：版本判定（2.1 = version >= 2.05）、morph 类型 9/10（flip/impulse）、
  关节之后的软体计数。关节类型非 0（2.1 扩展）时不猜布局：告警并停止解析尾部。
"""

from __future__ import annotations

import struct
import sys
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ──────────────────────────────── 常量 ────────────────────────────────

PMX_MAGIC = b"PMX "
PMX_VERSION_MIN = 2.0
PMX_VERSION_MAX = 2.1

WEIGHT_TYPE_NAMES = ("BDEF1", "BDEF2", "BDEF4", "SDEF", "QDEF")
MORPH_TYPE_NAMES = (
    "group", "vertex", "bone", "uv", "uv1", "uv2", "uv3", "uv4",
    "material", "flip", "impulse",
)
MORPH_PANEL_NAMES = ("hidden", "eyebrow", "eye", "mouth", "other")

#: 材质描画标志位（PMX 2.0 规范）
MATERIAL_FLAG = {
    "doubleSided": 0x01,
    "groundShadow": 0x02,
    "selfShadowMap": 0x04,
    "selfShadow": 0x08,
    "edge": 0x10,
}

#: 骨骼标志位（顺序按 PMX 2.0 公开规范；0x0200 是纯标志，无附加数据）
BONE_FLAG = {
    "tailIsBone": 0x0001,
    "rotatable": 0x0002,
    "translatable": 0x0004,
    "visible": 0x0008,
    "operable": 0x0010,
    "ik": 0x0020,
    "inheritLocal": 0x0040,
    "inheritRotation": 0x0080,
    "inheritTranslation": 0x0100,
    "physicsAfterDeform": 0x0200,
    "fixedAxis": 0x0400,
    "localAxis": 0x0800,
    "externalParent": 0x1000,
}

#: 解析上限：坏文件里的巨大 count 必须在分配前拦住（与引擎适配器同口径）
LIMIT = {
    "vertices": 4_000_000,
    "faceIndices": 12_000_000,
    "textures": 65_536,
    "materials": 65_536,
    "bones": 65_536,
    "morphs": 65_536,
    "frames": 65_536,
    "rigidBodies": 65_536,
    "joints": 65_536,
    "morphOffsets": 12_000_000,
}


class PmxError(Exception):
    """PMX 文件损坏、截断、版本不支持或读不动时抛出的异常。"""

    def __init__(self, message: str, offset: int = -1, section: str = ""):
        super().__init__(message)
        self.offset = offset
        self.section = section


# ──────────────────────────────── 数据结构 ────────────────────────────────

@dataclass
class Header:
    version: float
    version_label: str
    header_size: int
    globals: bytes
    encoding: int
    encoding_name: str
    additional_uv_count: int
    index_sizes: dict[str, int]


@dataclass
class VertexBlock:
    count: int
    positions: array
    normals: array
    uvs: array
    additional_uvs: array
    weight_types: bytearray
    bone_indices: array
    bone_weights: array
    sdef: dict | None
    edge_scales: array

    def weight_stats(self) -> dict[str, int]:
        """各权重类型的顶点数（BDEF1/BDEF2/BDEF4/SDEF/QDEF）。"""
        counts = {name: 0 for name in WEIGHT_TYPE_NAMES}
        for t in self.weight_types:
            counts[WEIGHT_TYPE_NAMES[t]] += 1
        return counts


@dataclass
class Material:
    index: int
    name: str
    name_en: str
    diffuse: tuple
    specular: tuple
    specular_power: float
    ambient: tuple
    flags: int
    edge_color: tuple
    edge_size: float
    texture_index: int
    sphere_texture_index: int
    sphere_mode: int
    toon_mode: int
    toon_index: int
    toon_internal: int
    memo: str
    surface_count: int

    @property
    def double_sided(self) -> bool:
        return bool(self.flags & MATERIAL_FLAG["doubleSided"])

    @property
    def has_edge(self) -> bool:
        return bool(self.flags & MATERIAL_FLAG["edge"])


@dataclass
class Bone:
    index: int
    name: str
    name_en: str
    position: tuple
    parent_index: int
    layer: int
    flags: int
    tail_bone_index: int
    tail_offset: tuple | None
    inherit: dict | None
    fixed_axis: tuple | None
    local_axis: dict | None
    external_parent: int | None
    ik: dict | None

    @property
    def is_ik(self) -> bool:
        return bool(self.flags & BONE_FLAG["ik"])


@dataclass
class Morph:
    index: int
    name: str
    name_en: str
    panel: int
    panel_name: str
    type: int
    type_name: str
    offset_count: int
    data: dict


@dataclass
class RigidBody:
    index: int
    name: str
    name_en: str
    bone_index: int
    group: int
    collision_mask: int
    shape: int
    size: tuple
    position: tuple
    rotation: tuple
    mass: float
    linear_damping: float
    angular_damping: float
    restitution: float
    friction: float
    physics_mode: int


@dataclass
class Joint:
    index: int
    name: str
    name_en: str
    type: int
    rigid_a: int
    rigid_b: int
    position: tuple
    rotation: tuple
    movement_min: tuple
    movement_max: tuple
    rotation_min: tuple
    rotation_max: tuple
    spring_movement: tuple
    spring_rotation: tuple


@dataclass
class PmxModel:
    path: str | None
    file_size: int
    header: Header
    name: str
    name_en: str
    comment: str
    comment_en: str
    vertices: VertexBlock
    faces: array
    textures: list[str]
    materials: list[Material]
    bones: list[Bone]
    morphs: list[Morph]
    display_frame_count: int
    rigid_bodies: list[RigidBody]
    joints: list[Joint]
    rigid_body_count: int
    joint_count: int
    soft_body_count: int
    warnings: list[str] = field(default_factory=list)

    # ── 便捷属性（语义层/贴图层共用）──
    @property
    def version(self) -> float:
        return self.header.version

    @property
    def vertex_count(self) -> int:
        return self.vertices.count

    @property
    def triangle_count(self) -> int:
        return len(self.faces) // 3

    @property
    def positions(self) -> array:
        return self.vertices.positions

    @property
    def counts(self) -> dict[str, int]:
        return {
            "vertices": self.vertex_count,
            "triangles": self.triangle_count,
            "materials": len(self.materials),
            "bones": len(self.bones),
            "morphs": len(self.morphs),
            "rigidBodies": self.rigid_body_count,
            "joints": self.joint_count,
        }


# ──────────────────────────────── 读取器 ────────────────────────────────

_S = {
    "u8": struct.Struct("<B"),
    "i8": struct.Struct("<b"),
    "u16": struct.Struct("<H"),
    "i16": struct.Struct("<h"),
    "u32": struct.Struct("<I"),
    "i32": struct.Struct("<i"),
    "f32": struct.Struct("<f"),
}
_SIGNED_INDEX = {1: _S["i8"], 2: _S["i16"], 4: _S["i32"]}
_UNSIGNED_INDEX = {1: _S["u8"], 2: _S["u16"], 4: _S["u32"]}


def _decode_text(raw: bytes, encoding: int) -> str:
    """PMX 文本：去掉 BOM 与尾部 NUL（有些导出器会补 0）。"""
    if not raw:
        return ""
    if encoding == 0:
        even = len(raw) - (len(raw) & 1)
        text = raw[:even].decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.rstrip("\x00")


class _Reader:
    __slots__ = ("data", "pos", "size", "label")

    def __init__(self, data: bytes, label: str = "pmx"):
        self.data = data
        self.pos = 0
        self.size = len(data)
        self.label = label

    @property
    def remaining(self) -> int:
        return self.size - self.pos

    def need(self, n: int, what: str) -> None:
        if n < 0 or self.pos + n > self.size:
            raise PmxError(
                f"[pmx] 文件在「{what}」处截断：需要 {n} 字节，"
                f"剩余 {self.size - self.pos} 字节（偏移 {self.pos}）",
                self.pos,
                what,
            )

    def raw(self, n: int, what: str = "bytes") -> bytes:
        self.need(n, what)
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        return out

    def skip(self, n: int, what: str = "skip") -> None:
        self.need(n, what)
        self.pos += n

    def unpack(self, key: str, what: str):
        st = _S[key]
        try:
            value = st.unpack_from(self.data, self.pos)[0]
        except struct.error:
            raise PmxError(
                f"[pmx] 文件在「{what}」处截断（偏移 {self.pos}）", self.pos, what
            ) from None
        self.pos += st.size
        return value

    def u8(self, what: str = "u8") -> int:
        return self.unpack("u8", what)

    def i8(self, what: str = "i8") -> int:
        return self.unpack("i8", what)

    def u16(self, what: str = "u16") -> int:
        return self.unpack("u16", what)

    def i16(self, what: str = "i16") -> int:
        return self.unpack("i16", what)

    def u32(self, what: str = "u32") -> int:
        return self.unpack("u32", what)

    def i32(self, what: str = "i32") -> int:
        return self.unpack("i32", what)

    def f32(self, what: str = "f32") -> float:
        return self.unpack("f32", what)

    def index(self, width: int, signed: bool, what: str) -> int:
        table = _SIGNED_INDEX if signed else _UNSIGNED_INDEX
        st = table.get(width)
        if st is None:
            raise PmxError(
                f"[pmx] 索引宽度 {width} 非法（只允许 1/2/4 字节）", self.pos, what
            )
        try:
            value = st.unpack_from(self.data, self.pos)[0]
        except struct.error:
            raise PmxError(
                f"[pmx] 文件在「{what}」处截断（偏移 {self.pos}）", self.pos, what
            ) from None
        self.pos += width
        return value

    def text(self, encoding: int, what: str) -> str:
        length = self.i32(f"{what} 的字节长度")
        if length < 0:
            raise PmxError(
                f"[pmx] 「{what}」的字节长度 {length} 非法（不能为负）",
                self.pos - 4,
                what,
            )
        if length == 0:
            return ""
        return _decode_text(self.raw(length, what), encoding)


def _read_count(r: _Reader, what: str, limit: int, min_bytes_per_item: int = 1) -> int:
    count = r.u32(f"{what} 数量")
    if count > limit:
        raise PmxError(
            f"[pmx] {what} 数量 {count} 超过上限 {limit}（文件可能已损坏）",
            r.pos - 4,
            what,
        )
    if count > 0 and count * min_bytes_per_item > r.remaining:
        raise PmxError(
            f"[pmx] {what} 数量 {count} 与剩余字节不符"
            f"（最少需要 {count * min_bytes_per_item} 字节，剩余 {r.remaining}）",
            r.pos - 4,
            what,
        )
    return count


def _warn(warnings: list[str], message: str) -> None:
    if message not in warnings:
        warnings.append(message)


# ──────────────────────────────── 头部 ────────────────────────────────

def _read_header(r: _Reader, warnings: list[str]) -> Header:
    magic = bytes(r.raw(4, "magic"))
    if magic != PMX_MAGIC:
        raise PmxError(
            f'[pmx] 不是 PMX 文件：magic = {magic!r}（期望 b"PMX "，注意末尾空格）',
            0,
            "magic",
        )
    version = r.f32("版本")
    if not (version >= PMX_VERSION_MIN - 1e-4):
        raise PmxError(
            f"[pmx] 不支持的 PMX 版本 {version}（只支持 2.0 / 2.1）", 4, "version"
        )
    if version > PMX_VERSION_MAX + 1e-4:
        _warn(
            warnings,
            f"[pmx] 文件版本 {version} 高于 2.1 → 按 2.1 规则尽力解析（未识别字段会告警）",
        )
    header_size = r.u8("头长度")
    if header_size < 8:
        raise PmxError(
            f"[pmx] 头长度 {header_size} 非法（至少 8 个 global flag）", 8, "header"
        )
    if header_size > 64:
        raise PmxError(f"[pmx] 头长度 {header_size} 不合理（> 64）", 8, "header")
    globals_bytes = r.raw(header_size, "global flags")
    if header_size > 8:
        _warn(
            warnings,
            f"[pmx] 头里有 {header_size} 个 global flag（前 8 个按 2.0 解释，其余忽略）",
        )
    encoding = globals_bytes[0]
    if encoding not in (0, 1):
        raise PmxError(
            f"[pmx] 文本编码标志 {encoding} 非法（0=UTF-16LE，1=UTF-8）", 9, "encoding"
        )
    additional_uv_count = globals_bytes[1]
    if additional_uv_count > 4:
        raise PmxError(
            f"[pmx] 附加 UV 数 {additional_uv_count} 非法（0~4）", 10, "additionalUv"
        )
    index_sizes = {
        "vertex": globals_bytes[2],
        "texture": globals_bytes[3],
        "material": globals_bytes[4],
        "bone": globals_bytes[5],
        "morph": globals_bytes[6],
        "rigidBody": globals_bytes[7],
    }
    for key, width in index_sizes.items():
        if width not in (1, 2, 4):
            raise PmxError(
                f"[pmx] {key} 索引宽度 {width} 非法（只允许 1/2/4 字节）",
                9,
                "indexSizes",
            )
    return Header(
        version=version,
        version_label="2.1" if version >= 2.05 - 1e-4 else "2.0",
        header_size=header_size,
        globals=globals_bytes,
        encoding=encoding,
        encoding_name="utf-16le" if encoding == 0 else "utf-8",
        additional_uv_count=additional_uv_count,
        index_sizes=index_sizes,
    )


# ──────────────────────────────── 顶点 / 面 ────────────────────────────────

def _read_vertices(
    r: _Reader, header: Header, warnings: list[str]
) -> VertexBlock:
    add_uv = header.additional_uv_count
    min_bytes = 32 + add_uv * 16 + 1 + 4 + 4  # 位置法线UV + 附加UV + type + 最小权重 + edge
    count = _read_count(r, "顶点", LIMIT["vertices"], min_bytes)
    bone_width = header.index_sizes["bone"]
    signed_bone = _SIGNED_INDEX[bone_width]

    positions = array("f")
    normals = array("f")
    uvs = array("f")
    additional_uvs = array("f")
    edge_scales = array("f")
    weight_types = bytearray(count)
    bone_indices = array("i", [-1]) * (count * 4)
    bone_weights = array("f", [0.0]) * (count * 4)
    sdef_c = sdef_r0 = sdef_r1 = None
    sdef_count = 0

    s_fixed = struct.Struct("<8f")
    s_add_uv = struct.Struct(f"<{add_uv * 4}f") if add_uv else None
    s_bdef2 = struct.Struct("<f")
    s_sdef_tail = struct.Struct("<9f")
    s4f = struct.Struct("<4f")
    s2f = struct.Struct("<2f")
    data = r.data
    off = r.pos
    try:
        for i in range(count):
            # 32 字节固定前缀（pos/normal/uv）
            if off + 32 > r.size:
                raise PmxError(
                    f"[pmx] 文件在「顶点 {i} 的 position/normal/uv」处截断（偏移 {off}）",
                    off,
                    "vertices",
                )
            x, y, z, nx, ny, nz, u, v = s_fixed.unpack_from(data, off)
            off += 32
            positions.extend((x, y, z))
            normals.extend((nx, ny, nz))
            uvs.extend((u, v))
            if s_add_uv is not None:
                if off + add_uv * 16 > r.size:
                    raise PmxError(
                        f"[pmx] 文件在「顶点 {i} 的附加 UV」处截断（偏移 {off}）",
                        off,
                        "vertices",
                    )
                additional_uvs.extend(s_add_uv.unpack_from(data, off))
                off += add_uv * 16
            if off >= r.size:
                raise PmxError(
                    f"[pmx] 文件在「顶点 {i} 的权重类型」处截断（偏移 {off}）",
                    off,
                    "vertices",
                )
            wt = data[off]
            off += 1
            if wt > 4:
                raise PmxError(
                    f"[pmx] 顶点 {i} 的权重类型 {wt} 未知"
                    "（只支持 0=BDEF1 / 1=BDEF2 / 2=BDEF4 / 3=SDEF / 4=QDEF）",
                    off - 1,
                    "weights",
                )
            weight_types[i] = wt
            base = i * 4
            if wt == 0:
                bone_indices[base] = signed_bone.unpack_from(data, off)[0]
                off += bone_width
                bone_weights[base] = 1.0
            elif wt == 1:
                bone_indices[base] = signed_bone.unpack_from(data, off)[0]
                bone_indices[base + 1] = signed_bone.unpack_from(data, off + bone_width)[0]
                off += bone_width * 2
                w0 = s_bdef2.unpack_from(data, off)[0]
                off += 4
                bone_weights[base] = w0
                bone_weights[base + 1] = 1.0 - w0
            elif wt == 2 or wt == 4:
                b0 = signed_bone.unpack_from(data, off)[0]
                b1 = signed_bone.unpack_from(data, off + bone_width)[0]
                b2 = signed_bone.unpack_from(data, off + bone_width * 2)[0]
                b3 = signed_bone.unpack_from(data, off + bone_width * 3)[0]
                off += bone_width * 4
                w0, w1, w2, w3 = s4f.unpack_from(data, off)
                off += 16
                bone_indices[base] = b0
                bone_indices[base + 1] = b1
                bone_indices[base + 2] = b2
                bone_indices[base + 3] = b3
                bone_weights[base] = w0
                bone_weights[base + 1] = w1
                bone_weights[base + 2] = w2
                bone_weights[base + 3] = w3
            else:  # SDEF：BDEF2 + C/R0/R1 三个球
                if sdef_c is None:
                    sdef_c = array("f", [0.0]) * (count * 3)
                    sdef_r0 = array("f", [0.0]) * (count * 3)
                    sdef_r1 = array("f", [0.0]) * (count * 3)
                bone_indices[base] = signed_bone.unpack_from(data, off)[0]
                bone_indices[base + 1] = signed_bone.unpack_from(data, off + bone_width)[0]
                off += bone_width * 2
                w0 = s_bdef2.unpack_from(data, off)[0]
                off += 4
                bone_weights[base] = w0
                bone_weights[base + 1] = 1.0 - w0
                tail = s_sdef_tail.unpack_from(data, off)
                off += 36
                sdef_c[i * 3:i * 3 + 3] = array("f", tail[0:3])
                sdef_r0[i * 3:i * 3 + 3] = array("f", tail[3:6])
                sdef_r1[i * 3:i * 3 + 3] = array("f", tail[6:9])
                sdef_count += 1
            if off + 4 > r.size:
                raise PmxError(
                    f"[pmx] 文件在「顶点 {i} 的 edge scale」处截断（偏移 {off}）",
                    off,
                    "vertices",
                )
            edge_scales.append(s_bdef2.unpack_from(data, off)[0])
            off += 4
    except (struct.error, ValueError, IndexError) as exc:
        raise PmxError(
            f"[pmx] 顶点数据截断或损坏（偏移 {off}）：{exc}", off, "vertices"
        ) from None
    r.pos = off

    if sdef_count:
        _warn(warnings, f"[pmx] SDEF 权重顶点 {sdef_count} 个（保留原数据，不转换）")
    return VertexBlock(
        count=count,
        positions=positions,
        normals=normals,
        uvs=uvs,
        additional_uvs=additional_uvs,
        weight_types=weight_types,
        bone_indices=bone_indices,
        bone_weights=bone_weights,
        sdef=(
            {"count": sdef_count, "c": sdef_c, "r0": sdef_r0, "r1": sdef_r1}
            if sdef_count
            else None
        ),
        edge_scales=edge_scales,
    )


def _read_index_block(
    r: _Reader, count: int, width: int, what: str
) -> array:
    """批量读无符号索引（面/顶点类），按小端转本机字节序。"""
    nbytes = count * width
    r.need(nbytes, what)
    raw = r.data[r.pos:r.pos + nbytes]
    r.pos += nbytes
    typecode = {1: "B", 2: "H", 4: "I"}.get(width)
    if typecode is None:
        raise PmxError(f"[pmx] 索引宽度 {width} 非法（只允许 1/2/4 字节）", r.pos, what)
    arr = array(typecode)
    arr.frombytes(raw)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr


def _read_faces(r: _Reader, header: Header) -> array:
    count = _read_count(r, "面索引", LIMIT["faceIndices"], 1)
    if count % 3 != 0:
        raise PmxError(
            f"[pmx] 面索引数量 {count} 不是 3 的倍数（PMX 的 surface 必须是三角形列表）",
            r.pos - 4,
            "faces",
        )
    faces = _read_index_block(r, count, header.index_sizes["vertex"], "面索引")
    return faces


# ──────────────────────────────── 材质 ────────────────────────────────

def _read_materials(
    r: _Reader, header: Header, warnings: list[str]
) -> tuple[list[Material], int]:
    count = _read_count(r, "材质", LIMIT["materials"], 2)
    enc = header.encoding
    tex_width = header.index_sizes["texture"]
    materials: list[Material] = []
    for i in range(count):
        name = r.text(enc, f"材质 {i} 的名称")
        name_en = r.text(enc, f"材质 {i} 的通用名")
        diffuse = (r.f32(), r.f32(), r.f32(), r.f32())
        specular = (r.f32(), r.f32(), r.f32())
        specular_power = r.f32()
        ambient = (r.f32(), r.f32(), r.f32())
        flags = r.u8()
        edge_color = (r.f32(), r.f32(), r.f32(), r.f32())
        edge_size = r.f32()
        texture_index = r.index(tex_width, True, f"材质 {i} 的贴图索引")
        sphere_texture_index = r.index(tex_width, True, f"材质 {i} 的 sph 贴图索引")
        sphere_mode = r.u8()
        toon_mode = r.u8()
        toon_index = -1
        toon_internal = -1
        if toon_mode == 0:
            toon_index = r.index(tex_width, True, f"材质 {i} 的 toon 贴图索引")
        elif toon_mode == 1:
            toon_internal = r.u8()
        else:
            _warn(warnings, f"[pmx] 材质「{name}」的 toon 模式 {toon_mode} 未知（按无 toon 处理）")
        memo = r.text(enc, f"材质 {i} 的备注")
        surface_count = r.i32(f"材质 {i} 的面索引数")
        if surface_count < 0:
            _warn(warnings, f"[pmx] 材质「{name}」的面索引数 {surface_count} 为负 → 按 0 处理")
        elif surface_count % 3 != 0:
            _warn(
                warnings,
                f"[pmx] 材质「{name}」的面索引数 {surface_count} 不是 3 的倍数 → 末尾索引丢弃",
            )
        materials.append(
            Material(
                index=i,
                name=name,
                name_en=name_en,
                diffuse=diffuse,
                specular=specular,
                specular_power=specular_power,
                ambient=ambient,
                flags=flags,
                edge_color=edge_color,
                edge_size=edge_size,
                texture_index=texture_index,
                sphere_texture_index=sphere_texture_index,
                sphere_mode=sphere_mode,
                toon_mode=toon_mode,
                toon_index=toon_index,
                toon_internal=toon_internal,
                memo=memo,
                surface_count=surface_count,
            )
        )
    return materials, count


# ──────────────────────────────── 骨骼 ────────────────────────────────

def _read_bones(r: _Reader, header: Header, warnings: list[str]) -> list[Bone]:
    count = _read_count(r, "骨骼", LIMIT["bones"], 2)
    enc = header.encoding
    bone_width = header.index_sizes["bone"]
    bones: list[Bone] = []
    for i in range(count):
        name = r.text(enc, f"骨骼 {i} 的名称")
        name_en = r.text(enc, f"骨骼 {i} 的通用名")
        position = (r.f32(), r.f32(), r.f32())
        parent_index = r.index(bone_width, True, f"骨骼 {i} 的父骨骼索引")
        if parent_index >= count or parent_index < -1:
            _warn(
                warnings,
                f"[pmx] 骨骼「{name}」的父骨骼索引 {parent_index} 越界（骨骼数 {count}）→ 按无父处理",
            )
            parent_index = -1
        layer = r.i32()
        flags = r.u16()
        tail_bone_index = -1
        tail_offset = None
        if flags & BONE_FLAG["tailIsBone"]:
            tail_bone_index = r.index(bone_width, True, f"骨骼 {i} 的尾端骨骼索引")
        else:
            tail_offset = (r.f32(), r.f32(), r.f32())
        inherit = None
        if flags & (
            BONE_FLAG["inheritLocal"]
            | BONE_FLAG["inheritRotation"]
            | BONE_FLAG["inheritTranslation"]
        ):
            inherit_parent = r.index(bone_width, True, f"骨骼 {i} 的付与父索引")
            if inherit_parent >= count or inherit_parent < -1:
                _warn(
                    warnings,
                    f"[pmx] 骨骼「{name}」的付与父索引 {inherit_parent} 越界 → 按无父处理",
                )
                inherit_parent = -1
            inherit = {
                "parent_index": inherit_parent,
                "weight": r.f32(),
                "local": bool(flags & BONE_FLAG["inheritLocal"]),
                "rotation": bool(flags & BONE_FLAG["inheritRotation"]),
                "translation": bool(flags & BONE_FLAG["inheritTranslation"]),
            }
        fixed_axis = None
        if flags & BONE_FLAG["fixedAxis"]:
            fixed_axis = (r.f32(), r.f32(), r.f32())
        local_axis = None
        if flags & BONE_FLAG["localAxis"]:
            local_axis = {
                "x": (r.f32(), r.f32(), r.f32()),
                "z": (r.f32(), r.f32(), r.f32()),
            }
        external_parent = None
        if flags & BONE_FLAG["externalParent"]:
            external_parent = r.i32()
        ik = None
        if flags & BONE_FLAG["ik"]:
            target_index = r.index(bone_width, True, f"骨骼 {i} 的 IK 目标索引")
            loop_count = r.i32()
            limit_radian = r.f32()
            link_count = _read_count(r, f"骨骼 {i} 的 IK 链接", LIMIT["bones"], 1)
            links = []
            for k in range(link_count):
                link_bone = r.index(bone_width, True, f"骨骼 {i} 的 IK 链接 {k} 骨骼索引")
                has_limit = r.u8()
                limit = None
                if has_limit:
                    limit = {
                        "min": (r.f32(), r.f32(), r.f32()),
                        "max": (r.f32(), r.f32(), r.f32()),
                    }
                links.append({"bone_index": link_bone, "has_limit": bool(has_limit), "limit": limit})
            ik = {
                "target_index": target_index,
                "loop_count": loop_count,
                "limit_radian": limit_radian,
                "links": links,
            }
        bones.append(
            Bone(
                index=i,
                name=name,
                name_en=name_en,
                position=position,
                parent_index=parent_index,
                layer=layer,
                flags=flags,
                tail_bone_index=tail_bone_index,
                tail_offset=tail_offset,
                inherit=inherit,
                fixed_axis=fixed_axis,
                local_axis=local_axis,
                external_parent=external_parent,
                ik=ik,
            )
        )
    return bones


# ──────────────────────────────── morph ────────────────────────────────

def _morph_offset_stride(type_id: int, widths: dict[str, int]) -> int:
    v = widths["vertex"]
    m = widths["morph"]
    mat = widths["material"]
    bone = widths["bone"]
    rb = widths["rigidBody"]
    if type_id in (0, 9):
        return m + 4
    if type_id == 1:
        return v + 12
    if type_id == 2:
        return bone + 12 + 16
    if 3 <= type_id <= 7:
        return v + 16
    if type_id == 8:
        return mat + 1 + 28 * 4
    if type_id == 10:
        return rb + 1 + 6 * 4
    return -1


def _read_morph_offsets(
    r: _Reader, header: Header, type_id: int, count: int, name: str
) -> dict:
    widths = header.index_sizes
    signed = lambda width, what: r.index(width, True, what)
    unsigned = lambda width, what: r.index(width, False, what)
    vw = widths["vertex"]
    mw = widths["morph"]
    matw = widths["material"]
    bw = widths["bone"]
    rbw = widths["rigidBody"]

    if type_id in (0, 9):  # group / flip：morph 索引 + 权重
        indices = array("i")
        weights = array("f")
        for k in range(count):
            indices.append(signed(mw, f"morph「{name}」的 offset #{k} morph 索引"))
            weights.append(r.f32())
        return {"kind": MORPH_TYPE_NAMES[type_id], "indices": indices, "weights": weights}
    if type_id == 1:  # vertex
        indices = array("I")
        offsets = array("f")
        for k in range(count):
            indices.append(unsigned(vw, f"morph「{name}」的 offset #{k} 顶点索引"))
            offsets.extend((r.f32(), r.f32(), r.f32()))
        return {"kind": "vertex", "indices": indices, "offsets": offsets}
    if type_id == 2:  # bone
        indices = array("i")
        translations = array("f")
        rotations = array("f")
        for k in range(count):
            indices.append(signed(bw, f"morph「{name}」的 offset #{k} 骨骼索引"))
            translations.extend((r.f32(), r.f32(), r.f32()))
            rotations.extend((r.f32(), r.f32(), r.f32(), r.f32()))
        return {
            "kind": "bone",
            "indices": indices,
            "translations": translations,
            "rotations": rotations,
        }
    if 3 <= type_id <= 7:  # uv / uv1..uv4
        indices = array("I")
        offsets = array("f")
        for k in range(count):
            indices.append(unsigned(vw, f"morph「{name}」的 offset #{k} 顶点索引"))
            offsets.extend((r.f32(), r.f32(), r.f32(), r.f32()))
        return {"kind": MORPH_TYPE_NAMES[type_id], "indices": indices, "offsets": offsets}
    if type_id == 8:  # material
        indices = array("i")
        calc_modes = array("B")
        offsets = array("f")
        for k in range(count):
            indices.append(signed(matw, f"morph「{name}」的 offset #{k} 材质索引"))
            calc_modes.append(r.u8())
            r.need(28 * 4, f"morph「{name}」的 offset #{k} 材质值")
            offsets.extend(struct.unpack_from("<28f", r.data, r.pos))
            r.pos += 28 * 4
        return {
            "kind": "material",
            "indices": indices,
            "calc_modes": calc_modes,
            "offsets": offsets,
        }
    if type_id == 10:  # impulse（PMX 2.1）
        indices = array("i")
        local_flags = array("B")
        velocities = array("f")
        torques = array("f")
        for k in range(count):
            indices.append(signed(rbw, f"morph「{name}」的 offset #{k} 刚体索引"))
            local_flags.append(r.u8())
            velocities.extend((r.f32(), r.f32(), r.f32()))
            torques.extend((r.f32(), r.f32(), r.f32()))
        return {
            "kind": "impulse",
            "indices": indices,
            "local_flags": local_flags,
            "velocities": velocities,
            "torques": torques,
        }
    raise PmxError(
        f"[pmx] morph「{name}」的类型 {type_id} 未知（只支持 0~10）",
        r.pos,
        "morphs",
    )


def _read_morphs(r: _Reader, header: Header, warnings: list[str]) -> tuple[list[Morph], int]:
    count = _read_count(r, "morph", LIMIT["morphs"], 2)
    enc = header.encoding
    morphs: list[Morph] = []
    for i in range(count):
        name = r.text(enc, f"morph {i} 的名称")
        name_en = r.text(enc, f"morph {i} 的通用名")
        panel = r.u8(f"morph {i} 的面板")
        type_id = r.u8(f"morph {i} 的类型")
        offset_count = _read_count(r, f"morph {i} 的 offset", LIMIT["morphOffsets"], 1)
        if type_id >= len(MORPH_TYPE_NAMES):
            raise PmxError(
                f"[pmx] morph「{name}」的类型 {type_id} 未知（只支持 0~10）",
                r.pos - 1,
                "morphs",
            )
        stride = _morph_offset_stride(type_id, header.index_sizes)
        if stride < 0:
            raise PmxError(
                f"[pmx] morph「{name}」的类型 {type_id} 无法计算记录长度", r.pos, "morphs"
            )
        needed = offset_count * stride
        if needed > r.remaining:
            raise PmxError(
                f"[pmx] 文件在「morph「{name}」的 {offset_count} 条 "
                f"{MORPH_TYPE_NAMES[type_id]} offset」处截断："
                f"需要 {needed} 字节，剩余 {r.remaining} 字节（偏移 {r.pos}）",
                r.pos,
                "morphs",
            )
        data = _read_morph_offsets(r, header, type_id, offset_count, name)
        morphs.append(
            Morph(
                index=i,
                name=name,
                name_en=name_en,
                panel=panel,
                panel_name=MORPH_PANEL_NAMES[panel] if panel < len(MORPH_PANEL_NAMES) else "other",
                type=type_id,
                type_name=MORPH_TYPE_NAMES[type_id],
                offset_count=offset_count,
                data=data,
            )
        )
    return morphs, count


# ──────────────────────────────── 显示枠 / 刚体 / 关节 ────────────────────────────────

def _read_display_frames(r: _Reader, header: Header) -> int:
    count = _read_count(r, "显示枠", LIMIT["frames"], 2)
    enc = header.encoding
    bone_width = header.index_sizes["bone"]
    morph_width = header.index_sizes["morph"]
    for i in range(count):
        r.text(enc, f"显示枠 {i} 的名称")
        r.text(enc, f"显示枠 {i} 的通用名")
        r.u8(f"显示枠 {i} 的特殊标志")
        element_count = _read_count(r, f"显示枠 {i} 的元素", LIMIT["frames"], 1)
        for k in range(element_count):
            etype = r.u8(f"显示枠 {i} 元素 {k} 的类型")
            if etype == 0:
                r.index(bone_width, True, f"显示枠 {i} 元素 {k} 的骨骼索引")
            elif etype == 1:
                r.index(morph_width, True, f"显示枠 {i} 元素 {k} 的 morph 索引")
            else:
                raise PmxError(
                    f"[pmx] 显示枠「{i}」的元素类型 {etype} 未知（只支持 0=骨骼 / 1=morph）",
                    r.pos - 1,
                    "displayFrames",
                )
    return count


def _read_rigid_bodies(
    r: _Reader, header: Header, bone_count: int, warnings: list[str]
) -> tuple[list[RigidBody], int]:
    count = _read_count(r, "刚体", LIMIT["rigidBodies"], 2)
    enc = header.encoding
    bone_width = header.index_sizes["bone"]
    bodies: list[RigidBody] = []
    for i in range(count):
        name = r.text(enc, f"刚体 {i} 的名称")
        name_en = r.text(enc, f"刚体 {i} 的通用名")
        bone_index = r.index(bone_width, True, f"刚体 {i} 的关联骨骼")
        if bone_index >= bone_count or bone_index < -1:
            _warn(
                warnings,
                f"[pmx] 刚体「{name}」的关联骨骼索引 {bone_index} 越界（骨骼数 {bone_count}）",
            )
        group = r.u8()
        collision_mask = r.u16()
        shape = r.u8()
        size = (r.f32(), r.f32(), r.f32())
        position = (r.f32(), r.f32(), r.f32())
        rotation = (r.f32(), r.f32(), r.f32())
        mass = r.f32()
        linear_damping = r.f32()
        angular_damping = r.f32()
        restitution = r.f32()
        friction = r.f32()
        physics_mode = r.u8()
        bodies.append(
            RigidBody(
                index=i,
                name=name,
                name_en=name_en,
                bone_index=bone_index,
                group=group,
                collision_mask=collision_mask,
                shape=shape,
                size=size,
                position=position,
                rotation=rotation,
                mass=mass,
                linear_damping=linear_damping,
                angular_damping=angular_damping,
                restitution=restitution,
                friction=friction,
                physics_mode=physics_mode,
            )
        )
    return bodies, count


def _read_joints(
    r: _Reader, header: Header, warnings: list[str]
) -> tuple[list[Joint], int, bool]:
    count = _read_count(r, "关节", LIMIT["joints"], 2)
    enc = header.encoding
    rb_width = header.index_sizes["rigidBody"]
    joints: list[Joint] = []
    stopped = False
    for i in range(count):
        name = r.text(enc, f"关节 {i} 的名称")
        name_en = r.text(enc, f"关节 {i} 的通用名")
        type_id = r.u8(f"关节 {i} 的类型")
        rigid_a = r.index(rb_width, True, f"关节 {i} 的刚体 A")
        rigid_b = r.index(rb_width, True, f"关节 {i} 的刚体 B")
        position = (r.f32(), r.f32(), r.f32())
        rotation = (r.f32(), r.f32(), r.f32())
        movement_min = (r.f32(), r.f32(), r.f32())
        movement_max = (r.f32(), r.f32(), r.f32())
        rotation_min = (r.f32(), r.f32(), r.f32())
        rotation_max = (r.f32(), r.f32(), r.f32())
        spring_movement = (r.f32(), r.f32(), r.f32())
        spring_rotation = (r.f32(), r.f32(), r.f32())
        joints.append(
            Joint(
                index=i,
                name=name,
                name_en=name_en,
                type=type_id,
                rigid_a=rigid_a,
                rigid_b=rigid_b,
                position=position,
                rotation=rotation,
                movement_min=movement_min,
                movement_max=movement_max,
                rotation_min=rotation_min,
                rotation_max=rotation_max,
                spring_movement=spring_movement,
                spring_rotation=spring_rotation,
            )
        )
        if type_id != 0:
            # PMX 2.1 的关节类型 1+ 布局未在 2.0 规范里定义：不猜，停止解析后续尾部数据
            _warn(
                warnings,
                f"[pmx] 关节「{name}」的类型 {type_id} 未支持（PMX 2.1）→ 停止解析后续尾部数据",
            )
            stopped = True
            r.pos = r.size
            break
    return joints, count, stopped


# ──────────────────────────────── 主解析入口 ────────────────────────────────

def parse_pmx(data: bytes, label: str = "pmx") -> PmxModel:
    """解析 PMX 字节（2.0/2.1）；非法输入抛 :class:`PmxError`。"""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("parse_pmx 需要 bytes/bytearray/memoryview")
    data = bytes(data)
    if len(data) < 17:
        raise PmxError(
            "[pmx] 文件太小（< 17 字节），不是完整的 PMX 头", 0, "header"
        )
    warnings: list[str] = []
    r = _Reader(data, label)
    header = _read_header(r, warnings)
    enc = header.encoding

    name = r.text(enc, "模型名")
    name_en = r.text(enc, "模型通用名")
    comment = r.text(enc, "模型注释")
    comment_en = r.text(enc, "模型通用注释")

    vertices = _read_vertices(r, header, warnings)
    faces = _read_faces(r, header)
    if faces and vertices.count:
        vc = vertices.count
        if max(faces) >= vc:
            bad_i = next(i for i, v in enumerate(faces) if v >= vc)
            raise PmxError(
                f"[pmx] 面索引 #{bad_i} = {faces[bad_i]} 越界（顶点数 {vc}）",
                -1,
                "faces",
            )

    texture_count = _read_count(r, "贴图", LIMIT["textures"], 4)
    textures = [r.text(enc, f"贴图 {i} 的路径") for i in range(texture_count)]

    materials, _material_count = _read_materials(r, header, warnings)
    bones = _read_bones(r, header, warnings)
    morphs, _morph_count = _read_morphs(r, header, warnings)
    display_frame_count = _read_display_frames(r, header)
    rigid_bodies, rigid_body_count = _read_rigid_bodies(r, header, len(bones), warnings)
    joints, joint_count, joint_stopped = _read_joints(r, header, warnings)

    soft_body_count = 0
    if not joint_stopped:
        if header.version >= 2.05 - 1e-4 and r.remaining >= 4:
            soft_body_count = r.u32("软体数量")
            if soft_body_count > 0:
                _warn(
                    warnings,
                    f"[pmx] PMX 2.1 软体 {soft_body_count} 个：只读数量并跳过（不解析）",
                )
            r.pos = r.size
        elif r.remaining > 0:
            _warn(
                warnings,
                f"[pmx] 文件尾部还有 {r.remaining} 字节未解析（已忽略）",
            )
            r.pos = r.size
    elif r.remaining > 0:
        _warn(warnings, f"[pmx] 关节类型未支持，尾部剩余 {r.remaining} 字节跳过")

    return PmxModel(
        path=label,
        file_size=len(data),
        header=header,
        name=name,
        name_en=name_en,
        comment=comment,
        comment_en=comment_en,
        vertices=vertices,
        faces=faces,
        textures=textures,
        materials=materials,
        bones=bones,
        morphs=morphs,
        display_frame_count=display_frame_count,
        rigid_bodies=rigid_bodies,
        joints=joints,
        rigid_body_count=rigid_body_count,
        joint_count=joint_count,
        soft_body_count=soft_body_count,
        warnings=warnings,
    )


def parse_pmx_file(path: str | Path) -> PmxModel:
    """读文件并解析；读不动/解析失败都抛 :class:`PmxError`。"""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise PmxError(f"[pmx] 无法读取 PMX 文件 {p}: {exc}", -1, "io") from exc
    return parse_pmx(data, label=str(p))
