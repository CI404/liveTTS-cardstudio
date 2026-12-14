# -*- coding: utf-8 -*-
"""PMX 素材布局规划（卡 v3 打包共用，纯标准库）。

职责（PACKER_HANDOFF §1 / §11.4）：

* 在素材目录里定位 PMX（``--pmx`` 显式指定或自动扫描 ``*.pmx``）；
* 只解析 PMX 文件头到**贴图引用列表**（最小只读实现，**不替代** ``pmxkit`` 的完整分析；
  ``pmxkit`` 未合入时打包仍能把贴图按引用复制进卡）；
* 规划卡内 ``pmx/`` 目录：``pmx/<模型>.pmx`` + 贴图按 PMX 内相对路径（引用串逐字节一致，
  ``\\`` → ``/``）+ 可选 ``pmx/motion/*.vmd``；
* 给校验的 ``DirSource`` 提供 ``extra_files``（卡内虚拟路径 → 磁盘真实路径），
  让「打包前素材目录校验」能看到即将写进卡的 ``pmx/`` 文件，
  §11.4 的路径一致性（E8003）在源目录校验阶段也能成立。

设计约束：

* 不依赖 ``pmxkit`` / 第三方包；PMX 解析失败只记录警告，绝不抛裸异常；
* PMX 贴图路径在 Windows 上大小写不敏感，这里**逐级大小写不敏感**找磁盘文件；
  写进 zip 的条目名仍用 PMX 原始引用（大小写逐字节一致，见 §1）。
"""

import re
import struct
from pathlib import Path

from . import constants

__all__ = [
    "PmxParseError",
    "plan_pmx",
    "find_pmx",
    "find_gltf",
    "pmx_texture_refs",
    "card_entry_for_ref",
]


class PmxParseError(ValueError):
    """PMX 头部解析失败（截断 / 魔数不符 / 未知权重类型）。"""


# ---------------------------------------------------------------------------
# 扫描素材目录
# ---------------------------------------------------------------------------


def _is_hidden_rel(rel):
    return any(part.startswith(".") for part in rel.split("/"))


def _first_rel(root, candidates):
    for path in candidates:
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if _is_hidden_rel(rel):
            continue
        return rel
    return None


def find_pmx(src_dir):
    """在素材目录里找 ``*.pmx``，返回相对 posix 路径；没有返回 ``None``。

    优先级：``pmx/*.pmx`` → 根目录 ``*.pmx`` → 整棵目录（排序后第一个，保证可复现）。
    """
    root = Path(src_dir)
    if not root.is_dir():
        return None
    preferred = root / constants.PMX_DIR
    if preferred.is_dir():
        rel = _first_rel(root, sorted(preferred.glob("*" + constants.PMX_SUFFIX)))
        if rel:
            return rel
    rel = _first_rel(root, sorted(root.glob("*" + constants.PMX_SUFFIX)))
    if rel:
        return rel
    return _first_rel(root, sorted(root.rglob("*" + constants.PMX_SUFFIX)))


def find_gltf(src_dir):
    """在素材目录里找 ``*.gltf`` / ``*.glb``（自动判定 v3 用）；没有返回 ``None``。"""
    root = Path(src_dir)
    if not root.is_dir():
        return None
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in constants.GLTF_SUFFIXES:
            continue
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if _is_hidden_rel(rel):
            continue
        return rel
    return None


# ---------------------------------------------------------------------------
# 最小 PMX 头部解析：只取贴图引用列表
# ---------------------------------------------------------------------------


def pmx_texture_refs(pmx_path):
    """返回 PMX 贴图引用串列表（原样，含反斜杠）；解析失败抛 :class:`PmxParseError`。"""
    try:
        data = Path(pmx_path).read_bytes()
    except OSError as exc:
        raise PmxParseError("读取 PMX 失败：%s" % exc)
    return _texture_refs_from_bytes(data)


def _texture_refs_from_bytes(data):
    """从 PMX 字节里解析贴图引用列表。

    PMX 2.0/2.1 结构（只走到贴图表）：header → 4 段文本（模型名/英文名/注释/英文注释）
    → 顶点（按权重类型跳过）→ 面索引 → 贴图数 + 每张贴图的文本。
    """
    size = len(data)

    def check(offset, count, what):
        if offset < 0 or count < 0 or offset + count > size:
            raise PmxParseError("PMX 结构截断（%s，offset=%d）" % (what, offset))

    if size < 9 or data[:4] != b"PMX ":
        raise PmxParseError("不是 PMX 文件（魔数不符）")
    offset = 8  # 跳过 4 字节魔数 + 4 字节 version(float)
    check(offset, 1, "globals count")
    globals_count = data[offset]
    offset += 1
    if globals_count < 8:
        raise PmxParseError("PMX globals 数量不足（%d）" % globals_count)
    check(offset, globals_count, "globals")
    globals_bytes = data[offset:offset + globals_count]
    offset += globals_count
    encoding = globals_bytes[0]
    additional_uv = globals_bytes[1]
    vertex_index_size = globals_bytes[2]
    # PMX globals 字节序：0 编码 / 1 追加 UV / 2 顶点索引宽 / 3 贴图 / 4 材质 /
    # 5 骨骼索引宽 / 6 morph / 7 刚体。权重里存的是**骨骼索引**，宽度取 [5]；
    # 面索引才是顶点索引宽 [2]。两者不同的模型（如 花枪.pmx、可露凱.pmx）必须分开。
    bone_index_size = globals_bytes[5]
    if (
        additional_uv > 4
        or vertex_index_size not in (1, 2, 4)
        or bone_index_size not in (1, 2, 4)
    ):
        raise PmxParseError(
            "PMX globals 不合法（addUV=%d, vertexIndexSize=%d, boneIndexSize=%d）"
            % (additional_uv, vertex_index_size, bone_index_size)
        )
    codec = "utf-16-le" if encoding == 0 else "utf-8"

    def read_text(offset, what):
        check(offset, 4, what)
        length = struct.unpack_from("<i", data, offset)[0]
        offset += 4
        if length < 0:
            raise PmxParseError("PMX 文本长度为负（%s）" % what)
        check(offset, length, what)
        raw = data[offset:offset + length]
        offset += length
        return raw.decode(codec, errors="replace"), offset

    for _index in range(4):  # 模型名 / 模型英文名 / 注释 / 注释英文
        _text, offset = read_text(offset, "model info")
    check(offset, 4, "vertex count")
    vertex_count = struct.unpack_from("<i", data, offset)[0]
    offset += 4
    if vertex_count < 0:
        raise PmxParseError("PMX 顶点数为负")

    extra_uv_bytes = 16 * additional_uv
    # 权重尺寸表（BDEF1 / BDEF2 / BDEF4 / SDEF / QDEF）里的索引都是骨骼索引。
    weight_sizes = (
        bone_index_size,
        2 * bone_index_size + 4,
        4 * bone_index_size + 16,
        2 * bone_index_size + 40,
        4 * bone_index_size + 16,
    )
    for _index in range(vertex_count):
        offset += 32 + extra_uv_bytes  # 位置(12) + 法线(12) + UV(8) + 追加 UV
        check(offset, 1, "vertex weight type")
        weight_type = data[offset]
        offset += 1
        if weight_type >= len(weight_sizes):
            raise PmxParseError("PMX 顶点权重类型未知（%d）" % weight_type)
        offset += weight_sizes[weight_type]
        offset += 4  # 边缘缩放
    check(offset, 4, "face index count")
    face_index_count = struct.unpack_from("<i", data, offset)[0]
    offset += 4
    if face_index_count < 0:
        raise PmxParseError("PMX 面索引数为负")
    offset += face_index_count * vertex_index_size
    check(offset, 4, "texture count")
    texture_count = struct.unpack_from("<i", data, offset)[0]
    offset += 4
    if texture_count < 0:
        raise PmxParseError("PMX 贴图数为负")
    refs = []
    for _index in range(texture_count):
        ref, offset = read_text(offset, "texture path")
        refs.append(ref)
    return refs


# ---------------------------------------------------------------------------
# 引用 → 卡内路径 / 磁盘文件
# ---------------------------------------------------------------------------


def _split_ref(ref):
    """把 PMX 贴图引用拆成安全的相对路径段；不安全/空返回 ``None``。

    允许 ``\\``（视同 ``/``）与 ``./``；拒绝盘符、绝对路径、``..``、非法字符。
    """
    if not isinstance(ref, str):
        return None
    text = ref.strip()
    if not text:
        return None
    if "\x00" in text:
        return None
    posix = text.replace("\\", "/")
    if posix.startswith("/") or re.match(constants.DRIVE_PREFIX_PATTERN, posix):
        return None
    if re.search(constants.ILLEGAL_PATH_CHARS_PATTERN, posix):
        return None
    parts = []
    for part in posix.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    return parts


def _find_ci(base_dir, parts):
    """逐级大小写不敏感地在磁盘上找文件；找不到返回 ``None``。"""
    current = Path(base_dir)
    for part in parts:
        exact = current / part
        try:
            if exact.is_file() or exact.is_dir():
                current = exact
                continue
        except OSError:
            pass
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError:
            return None
        match = None
        lowered = part.lower()
        for candidate in entries:
            if candidate.name.lower() == lowered:
                match = candidate
                break
        if match is None:
            return None
        current = match
    try:
        return current if current.is_file() else None
    except OSError:
        return None


def card_entry_for_ref(ref):
    """PMX 贴图引用 → 卡内 ``pmx/...`` 条目名；不安全/空返回 ``None``。"""
    parts = _split_ref(ref)
    if parts is None:
        return None
    return constants.PMX_DIR + "/" + "/".join(parts)


# ---------------------------------------------------------------------------
# 规划
# ---------------------------------------------------------------------------


def _empty_plan():
    return {
        "found": False,
        "requested": False,
        "source": "",
        "source_rel": "",
        "source_display": "",
        "model": "",
        "anim": None,
        "extra_files": {},
        "texture_refs": [],
        "texture_count": 0,
        "missing_textures": [],
        "motion": {},
        "warnings": [],
        "errors": [],
        "prune_dir": "",
        "consumed": set(),
    }


def plan_pmx(src_dir, pmx=None):
    """规划素材目录里的 PMX 如何进入卡内 ``pmx/``。

    :param src_dir: 素材目录（卡根）。
    :param pmx: ``None`` 自动扫描；否则为相对素材目录或绝对路径的 PMX 文件。
    :return: plan dict（字段见 :func:`_empty_plan`）。不抛异常。
    """
    plan = _empty_plan()
    root = Path(src_dir)
    explicit = pmx is not None and str(pmx).strip() != ""
    plan["requested"] = explicit
    if explicit:
        spec = str(pmx).strip()
        candidate = Path(spec)
        if not candidate.is_absolute():
            candidate = root / candidate
        path = candidate
        plan["model"] = constants.PMX_DIR + "/" + Path(spec).name if Path(spec).name else ""
        try:
            plan["source_rel"] = path.resolve().relative_to(root.resolve()).as_posix()
        except (OSError, ValueError):
            plan["source_rel"] = ""
    else:
        rel = find_pmx(root)
        if rel is None:
            return plan
        path = root / rel
        plan["source_rel"] = rel
        plan["model"] = constants.PMX_DIR + "/" + path.name

    path = Path(path)
    plan["source"] = str(path)
    if plan["source_rel"]:
        plan["source_display"] = plan["source_rel"]
    else:
        # 源目录外的 PMX：只记文件名，避免把用户的绝对路径写进卡（可复现/不泄露路径）
        plan["source_display"] = path.name or str(path)
    if plan["model"]:
        plan["anim"] = {"type": "pmx", "model": plan["model"]}
    if not path.is_file():
        if explicit:
            plan["errors"].append("PMX 文件不存在：%s" % path)
        else:
            plan["anim"] = None
        return plan

    plan["found"] = True
    resolved_pmx = path.resolve()
    plan["extra_files"][plan["model"]] = str(resolved_pmx)
    plan["consumed"].add(str(resolved_pmx))
    try:
        plan["prune_dir"] = str(resolved_pmx.parent)
    except OSError:
        plan["prune_dir"] = ""

    # -- 贴图引用（pmxkit 未合入也能复制） -----------------------------------
    try:
        refs = pmx_texture_refs(path)
    except PmxParseError as exc:
        plan["warnings"].append("PMX 贴图列表解析失败，未复制贴图：%s" % exc)
        refs = []
    plan["texture_refs"] = list(refs)
    plan["texture_count"] = len(refs)
    seen = {plan["model"]}
    for raw in refs:
        parts = _split_ref(raw)
        if parts is None:
            plan["warnings"].append("跳过不安全的贴图引用：%s" % raw)
            continue
        entry = card_entry_for_ref(raw)
        if entry in seen:
            continue  # 同一文件被多次引用（大小写/分隔符不同）
        disk = _find_ci(path.parent, parts)
        if disk is None:
            plan["missing_textures"].append(raw)
            plan["errors"].append("贴图缺失：%s" % raw)
            continue
        seen.add(entry)
        resolved_disk = str(disk.resolve())
        plan["extra_files"][entry] = resolved_disk
        plan["consumed"].add(resolved_disk)

    # -- 可选 motion/*.vmd ----------------------------------------------------
    motion_dir = path.parent / constants.PMX_MOTION_DIR
    vmd_names = []
    if motion_dir.is_dir():
        for vmd in sorted(motion_dir.glob("*.vmd")):
            if not vmd.is_file():
                continue
            entry = constants.PMX_DIR + "/" + constants.PMX_MOTION_DIR + "/" + vmd.name
            if entry in seen:
                continue
            seen.add(entry)
            resolved_vmd = str(vmd.resolve())
            plan["extra_files"][entry] = resolved_vmd
            plan["consumed"].add(resolved_vmd)
            vmd_names.append(vmd.name)
    if vmd_names:
        idle_name = ""
        if "breathe.vmd" in vmd_names:
            idle_name = "breathe.vmd"
        elif "idle.vmd" in vmd_names:
            idle_name = "idle.vmd"
        motion_candidates = [name for name in vmd_names if name != idle_name]
        motion_name = ""
        if "wave.vmd" in motion_candidates:
            motion_name = "wave.vmd"
        elif motion_candidates:
            motion_name = motion_candidates[0]
        motion = {}
        if motion_name:
            motion["motion"] = constants.PMX_DIR + "/" + constants.PMX_MOTION_DIR + "/" + motion_name
        if idle_name:
            motion["idle"] = constants.PMX_DIR + "/" + constants.PMX_MOTION_DIR + "/" + idle_name
        plan["motion"] = motion
    return plan
