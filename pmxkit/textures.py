"""贴图统计：尺寸 / bytesDecoded / 预算 / 超大贴图清单，以及可选的 TGA→PNG 工具。

口径（与旧引擎 ``PmxAdapter`` 的 texturesUsed/Loaded 一致）：
  - ``used`` = 材质**主贴图**（material.texture_index）实际引用、按 PMX 原始引用串去重后的数量；
    sphere / toon 贴图不计入（旧运行时也不采样它们）。
  - ``loaded`` = 上述引用中在磁盘上找到文件的数量（大小写不敏感逐级兜底，见 resolve_texture_file）。
  - ``missing`` = 找不到的 **PMX 原始引用串** 列表。
  - 尺寸只读文件头（PNG / JPEG / BMP / TGA）；**DDS 不解析**。
  - ``bytesDecoded = Σ(w*h*4)``（只算拿得到尺寸的贴图）。
  - ``oversize`` = 最长边 > 2048 的贴图。
  - ``bytesBefore = Σ 磁盘文件大小``；不自动转换时 ``bytesAfter == bytesBefore``、``converted == 0``。

TGA→PNG 是**可选工具**（``tga_to_png_bytes`` / ``convert_tga_to_png``）：
``analyze()`` 不写任何文件，因此不会自动转换（卡里 TGA 原样复制时材质会得到 fallbackColor）。
"""

from __future__ import annotations

import os
import re
import struct
import unicodedata
import zlib
from pathlib import Path
from typing import Any

__all__ = [
    "MAX_TEXTURE_SIDE",
    "TEXTURE_BUDGET_BYTES",
    "probe_image_dimensions",
    "resolve_texture_file",
    "referenced_textures",
    "scan_textures",
    "tga_to_png_bytes",
    "convert_tga_to_png",
]

#: 运行时单张上限（设备 GL_MAX_TEXTURE_SIZE 拿不到时按 2048）；建议 ≤ 2048、推荐 ≤ 1024
MAX_TEXTURE_SIDE = 2048
#: 运行时默认解码后总量预算（RGBA 未压缩，128 MB）
TEXTURE_BUDGET_BYTES = 128 * 1024 * 1024

_ABS_RE = re.compile(r"^(?:[A-Za-z]:/|//)")
_SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
}


# ─────────────────────────────── 路径解析 ───────────────────────────────

def _resolve_parts(base: Path, parts: list[str]) -> tuple[Path | None, bool]:
    """逐级解析（先精确大小写，再 NFKC+casefold 兜底）。返回 (路径, 是否大小写不一致)。"""
    cur = base
    mismatch = False
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
            continue
        try:
            entries = os.listdir(cur)
        except OSError:
            return None, False
        if part in entries:
            cur = cur / part
            continue
        target = unicodedata.normalize("NFKC", part).casefold()
        matches = [
            e for e in entries
            if unicodedata.normalize("NFKC", e).casefold() == target
        ]
        if not matches:
            return None, False
        matches.sort()
        cur = cur / matches[0]
        mismatch = True
    if cur.is_file():
        return cur, mismatch
    return None, False


def resolve_texture_file(
    base_dir: str | Path, raw_ref: Any
) -> tuple[Path | None, bool]:
    """把 PMX 的贴图引用解析到磁盘文件。

    - 反斜杠 ``\\`` 视同 ``/``；前导 ``./`` 等忽略。
    - 逐级目录**大小写不敏感**兜底（HK416 的 ``pupil_hk416.png`` → 磁盘 ``Pupil_HK416.png``）。
    - 绝对路径（少见）：先按绝对路径找，找不到再退回 PMX 目录按文件名找。

    返回 ``(resolved_path | None, case_mismatch)``；``case_mismatch`` 表示命中了
    大小写不一致的实际文件（zip 条目名仍应使用 PMX 原始引用串以保证逐字节一致）。
    """
    base = Path(base_dir)
    if not isinstance(raw_ref, str) or not raw_ref.strip():
        return None, False
    s = raw_ref.replace("\\", "/").strip()
    if not s:
        return None, False
    if _ABS_RE.match(s):
        p = Path(s)
        if p.is_file():
            return p, False
        name = s.rsplit("/", 1)[-1]
        return _resolve_parts(base, [name]) if name else (None, False)
    if s.startswith("/"):
        p = Path(s)
        if p.is_file():
            return p, False
        name = s.rsplit("/", 1)[-1]
        return _resolve_parts(base, [name]) if name else (None, False)
    parts = s.split("/")
    exact = base.joinpath(*[p for p in parts if p not in ("", ".")])
    if exact.is_file():
        # Windows 上 is_file() 不区分大小写；仍逐级走一遍以判断大小写是否一致
        return _resolve_parts(base, parts)
    return _resolve_parts(base, parts)


# ─────────────────────────────── 只读文件头拿尺寸 ───────────────────────────────

def _png_dimensions(head: bytes) -> tuple[int, int] | None:
    if len(head) < 24 or head[12:16] != b"IHDR":
        return None
    w = int.from_bytes(head[16:20], "big")
    h = int.from_bytes(head[20:24], "big")
    if w <= 0 or h <= 0:
        return None
    return w, h


def _jpeg_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"\xff\xd8":
                return None
            while True:
                b = f.read(1)
                if not b:
                    return None
                if b != b"\xff":
                    continue
                marker = f.read(1)
                while marker == b"\xff":
                    marker = f.read(1)
                    if not marker:
                        return None
                if not marker:
                    return None
                m = marker[0]
                if m == 0xD9:  # EOI
                    return None
                if m == 0xDA:  # SOS：之后是压缩数据，不再有 SOF
                    return None
                if m == 0x01 or 0xD0 <= m <= 0xD7:  # 无长度的独立标记
                    continue
                length_bytes = f.read(2)
                if len(length_bytes) < 2:
                    return None
                length = int.from_bytes(length_bytes, "big")
                if length < 2:
                    return None
                if m in _SOF_MARKERS:
                    data = f.read(5)
                    if len(data) < 5:
                        return None
                    h = int.from_bytes(data[1:3], "big")
                    w = int.from_bytes(data[3:5], "big")
                    if w <= 0 or h <= 0:
                        return None
                    return w, h
                f.seek(length - 2, 1)
    except OSError:
        return None


def _bmp_dimensions(head: bytes) -> tuple[int, int] | None:
    if len(head) < 26 or head[:2] != b"BM":
        return None
    dib_size = int.from_bytes(head[14:18], "little")
    if dib_size == 12:  # BITMAPCOREHEADER
        w = int.from_bytes(head[18:20], "little", signed=True)
        h = int.from_bytes(head[20:22], "little", signed=True)
    else:
        w = int.from_bytes(head[18:22], "little", signed=True)
        h = int.from_bytes(head[22:26], "little", signed=True)
    w, h = abs(w), abs(h)
    if w <= 0 or h <= 0:
        return None
    return w, h


def _tga_dimensions(head: bytes) -> tuple[int, int] | None:
    if len(head) < 18:
        return None
    w = int.from_bytes(head[12:14], "little")
    h = int.from_bytes(head[14:16], "little")
    if w <= 0 or h <= 0:
        return None
    return w, h


def probe_image_dimensions(path: str | Path) -> tuple[str, int | None, int | None]:
    """只读文件头拿尺寸，返回 ``(format, width, height)``。

    格式按**文件头魔数**判断（有些球面贴图是 .spa/.sph 但实际是 PNG/BMP），
    TGA（无魔数）按扩展名兜底。DDS 直接返回 ``("dds", None, None)``（不解析）。
    """
    p = Path(path)
    try:
        with open(p, "rb") as f:
            head = f.read(32)
    except OSError:
        return "unreadable", None, None
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        dims = _png_dimensions(head)
        return "png", (dims[0] if dims else None), (dims[1] if dims else None)
    if head[:2] == b"\xff\xd8":
        dims = _jpeg_dimensions(p)
        return "jpeg", (dims[0] if dims else None), (dims[1] if dims else None)
    if head[:2] == b"BM":
        dims = _bmp_dimensions(head)
        return "bmp", (dims[0] if dims else None), (dims[1] if dims else None)
    if head[:4] == b"DDS ":
        return "dds", None, None
    ext = p.suffix.lower()
    if ext == ".tga":
        dims = _tga_dimensions(head)
        return "tga", (dims[0] if dims else None), (dims[1] if dims else None)
    if ext == ".png":
        dims = _png_dimensions(head)
        return "png", (dims[0] if dims else None), (dims[1] if dims else None)
    if ext in (".jpg", ".jpeg"):
        dims = _jpeg_dimensions(p)
        return "jpeg", (dims[0] if dims else None), (dims[1] if dims else None)
    if ext == ".bmp":
        dims = _bmp_dimensions(head)
        return "bmp", (dims[0] if dims else None), (dims[1] if dims else None)
    label = ext.lstrip(".") or "unknown"
    return label, None, None


# ─────────────────────────────── 引用收集 / 统计 ───────────────────────────────

def referenced_textures(model: Any) -> list[dict]:
    """材质主贴图引用：按 material 顺序，按 PMX 原始引用串去重。

    每项：``{"index": textureIndex, "raw": 原始引用串, "material": 首个引用它的材质下标}``。
    """
    textures = list(getattr(model, "textures", []) or [])
    seen: set[str] = set()
    out: list[dict] = []
    for material in list(getattr(model, "materials", []) or []):
        ti = getattr(material, "texture_index", -1)
        if not isinstance(ti, int) or ti < 0 or ti >= len(textures):
            continue
        raw = textures[ti]
        if not isinstance(raw, str):
            continue
        if raw in seen:
            continue
        seen.add(raw)
        out.append({"index": ti, "raw": raw, "material": getattr(material, "index", -1)})
    return out


def _warn(warnings: list[str], message: str) -> None:
    if message not in warnings:
        warnings.append(message)


def scan_textures(
    model: Any,
    pmx_dir: str | Path,
    warnings: list[str],
    errors: list[str] | None = None,
) -> dict:
    """统计材质主贴图（尺寸/预算/缺失/oversize）。

    返回::

        {
          "textures": {used, loaded, missing, converted, bytesBefore, bytesAfter,
                       bytesDecoded, oversize},
          "texturePaths": [原始引用串...],
          "textureResolved": {原始引用串: 磁盘绝对路径},
          "entries": {textureIndex: {"raw","path","format","width","height","status"}},
          "fallbackIndices": set[int],   # 需要 fallbackColor 的材质主贴图 index
        }
    """
    if errors is None:
        errors = []
    out = {
        "used": 0,
        "loaded": 0,
        "missing": [],
        "converted": 0,
        "bytesBefore": 0,
        "bytesAfter": 0,
        "bytesDecoded": 0,
        "oversize": [],
    }
    texture_paths: list[str] = []
    texture_resolved: dict[str, str] = {}
    entries: dict[int, dict] = {}
    fallback_indices: set[int] = set()
    fallback_raws: set[str] = set()
    case_mismatches: list[tuple[str, str]] = []
    seen_files: set[str] = set()
    oversize_seen: set[str] = set()

    textures = list(getattr(model, "textures", []) or [])
    for material in list(getattr(model, "materials", []) or []):
        ti = getattr(material, "texture_index", -1)
        if isinstance(ti, int) and ti >= len(textures) and ti >= 0:
            _warn(
                warnings,
                f"[pmx] 材质「{getattr(material, 'name', '')}」的贴图索引 {ti} 越界"
                f"（贴图数 {len(textures)}）→ 按无贴图处理",
            )
            fallback_indices.add(ti)

    refs = referenced_textures(model)
    texture_paths = [ref["raw"] for ref in refs]
    out["used"] = len(texture_paths)
    missing: list[str] = []

    for ref in refs:
        ti = ref["index"]
        raw = ref["raw"]
        resolved, mismatch = resolve_texture_file(pmx_dir, raw)
        entry = {
            "index": ti,
            "raw": raw,
            "path": None,
            "format": None,
            "width": None,
            "height": None,
            "status": "missing",
        }
        if resolved is None:
            missing.append(raw)
            entries[ti] = entry
            fallback_indices.add(ti)
            fallback_raws.add(raw)
            message = f"[pmx] 贴图缺失：{raw}（材质「{getattr(model.materials[ref['material']], 'name', '')}」走纯色 fallbackColor）"
            if message not in errors:
                errors.append(message)
            continue
        try:
            size = resolved.stat().st_size
        except OSError as exc:
            missing.append(raw)
            entry["status"] = "unreadable"
            fallback_indices.add(ti)
            fallback_raws.add(raw)
            error = f"[pmx] 贴图无法读取：{raw}（{exc}）"
            if error not in errors:
                errors.append(error)
            entries[ti] = entry
            continue
        out["loaded"] += 1
        entry["path"] = str(resolved)
        texture_resolved[raw] = str(resolved)
        if mismatch:
            case_mismatches.append((raw, resolved.name))

        fmt, w, h = probe_image_dimensions(resolved)
        entry["format"] = fmt
        entry["width"] = w
        entry["height"] = h
        real_key = _file_key(resolved)
        new_file = real_key not in seen_files
        if new_file:
            seen_files.add(real_key)
            out["bytesBefore"] += size

        if fmt == "dds":
            entry["status"] = "dds"
            fallback_indices.add(ti)
            fallback_raws.add(raw)
            _warn(
                warnings,
                f"[pmx] DDS 贴图不解析（偏差 D6），材质走 fallbackColor：{raw}",
            )
        elif fmt == "tga":
            entry["status"] = "tga"
            fallback_indices.add(ti)
            fallback_raws.add(raw)
            _warn(
                warnings,
                f"[pmx] TGA 贴图未转换（偏差 D6；analyze 不写文件，"
                f"可用 textures.convert_tga_to_png 手工转）：{raw}",
            )
        elif fmt in ("png", "jpeg", "bmp") and w and h:
            entry["status"] = "ok"
        else:
            entry["status"] = "unsupported"
            fallback_indices.add(ti)
            fallback_raws.add(raw)
            _warn(
                warnings,
                f"[pmx] 贴图格式/尺寸无法识别（{fmt}），材质走 fallbackColor：{raw}",
            )

        if w and h:
            if new_file:
                out["bytesDecoded"] += w * h * 4
            if max(w, h) > MAX_TEXTURE_SIDE and raw not in oversize_seen:
                oversize_seen.add(raw)
                out["oversize"].append({"path": raw, "w": int(w), "h": int(h)})
                _warn(
                    warnings,
                    f"[pmx] 贴图最长边 {max(w, h)} > {MAX_TEXTURE_SIDE}：{raw}（{w}x{h}）",
                )
        entries[ti] = entry

    # 同一原始引用串可能被多个 texture index 指向；按 raw 把 fallback 标到每个下标上
    for material in list(getattr(model, "materials", []) or []):
        ti = getattr(material, "texture_index", -1)
        if isinstance(ti, int) and 0 <= ti < len(textures) and textures[ti] in fallback_raws:
            fallback_indices.add(ti)

    out["missing"] = missing
    out["bytesAfter"] = out["bytesBefore"]  # 不做转换
    out["converted"] = 0

    if case_mismatches:
        examples = "、".join(f"{raw} → {disk}" for raw, disk in case_mismatches[:3])
        _warn(
            warnings,
            f"[pmx] 有 {len(case_mismatches)} 张贴图引用与磁盘大小写不一致（已按大小写不敏感找到；"
            f"卡内请按 PMX 原始引用串放置）：{examples}",
        )
    if out["bytesDecoded"] > TEXTURE_BUDGET_BYTES:
        _warn(
            warnings,
            f"[pmx] 贴图解码后总量 {out['bytesDecoded'] / 1048576:.1f} MB 超过 "
            f"{TEXTURE_BUDGET_BYTES // 1048576} MB 预算（report.textures.bytesDecoded）",
        )
    return {
        "textures": out,
        "texturePaths": texture_paths,
        "textureResolved": texture_resolved,
        "entries": entries,
        "fallbackIndices": fallback_indices,
    }


def _file_key(path: Path) -> str:
    try:
        return os.path.normcase(str(path.resolve()))
    except OSError:
        return os.path.normcase(str(path))


# ─────────────────────────────── TGA→PNG（可选工具） ───────────────────────────────

def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _rgba_png(width: int, height: int, rgba: bytes) -> bytes:
    """把 RGBA8 行优先像素编码成 PNG（颜色类型 6，不做过滤）。"""
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0
        rows.extend(rgba[y * stride:(y + 1) * stride])
    raw = bytes(rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


def tga_to_png_bytes(data: bytes) -> bytes:
    """纯标准库 TGA → PNG（支持 1/2/3 与 RLE 9/10/11，8/24/32 位）。

    不支持的类型/位深抛 ``ValueError``；这是给打包器/交付阶段的可选工具，
    ``analyze()`` 不会调用它。
    """
    if len(data) < 18:
        raise ValueError("TGA 数据太短（< 18 字节头）")
    id_len = data[0]
    cmap_type = data[1]
    image_type = data[2]
    cmap_first = int.from_bytes(data[3:5], "little")
    cmap_len = int.from_bytes(data[5:7], "little")
    cmap_depth = data[7]
    width = int.from_bytes(data[12:14], "little")
    height = int.from_bytes(data[14:16], "little")
    bpp = data[16]
    descriptor = data[17]
    if width <= 0 or height <= 0:
        raise ValueError(f"TGA 宽高非法：{width}x{height}")
    if image_type not in (1, 2, 3, 9, 10, 11):
        raise ValueError(f"TGA 图像类型 {image_type} 不支持")
    if bpp not in (8, 24, 32):
        raise ValueError(f"TGA 位深 {bpp} 不支持")
    pos = 18 + id_len
    cmap: list[tuple[int, int, int, int]] = []
    if cmap_type == 1:
        entry_size = (cmap_depth + 7) // 8
        if entry_size not in (3, 4):
            raise ValueError(f"TGA 调色板位深 {cmap_depth} 不支持")
        if pos + cmap_len * entry_size > len(data):
            raise ValueError("TGA 调色板数据截断")
        for _ in range(cmap_len):
            b = data[pos]
            g = data[pos + 1]
            r = data[pos + 2]
            a = data[pos + 3] if entry_size == 4 else 255
            cmap.append((r, g, b, a))
            pos += entry_size
    elif cmap_type not in (0,):
        raise ValueError(f"TGA 调色板类型 {cmap_type} 不支持")

    pixel_size = (bpp + 7) // 8
    total = width * height
    is_rle = image_type in (9, 10, 11)
    is_gray = image_type in (3, 11)
    is_mapped = image_type in (1, 9)

    def read_pixel() -> tuple[int, int, int, int]:
        nonlocal pos
        if pos + pixel_size > len(data):
            raise ValueError("TGA 像素数据截断")
        if is_gray:
            g = data[pos]
            pos += 1
            return (g, g, g, 255)
        if is_mapped:
            idx = int.from_bytes(data[pos:pos + pixel_size], "little") - cmap_first
            pos += pixel_size
            if idx < 0 or idx >= len(cmap):
                raise ValueError(f"TGA 调色板索引 {idx} 越界")
            return cmap[idx]
        b = data[pos]
        g = data[pos + 1]
        r = data[pos + 2]
        a = data[pos + 3] if pixel_size == 4 else 255
        pos += pixel_size
        return (r, g, b, a)

    pixels: list[tuple[int, int, int, int]] = []
    if is_rle:
        while len(pixels) < total:
            if pos >= len(data):
                raise ValueError("TGA RLE 数据截断")
            header = data[pos]
            pos += 1
            count = (header & 0x7F) + 1
            if header & 0x80:
                px = read_pixel()
                pixels.extend([px] * count)
            else:
                for _ in range(count):
                    pixels.append(read_pixel())
        pixels = pixels[:total]
    else:
        for _ in range(total):
            pixels.append(read_pixel())

    top_origin = bool(descriptor & 0x20)
    right_origin = bool(descriptor & 0x10)
    out = bytearray(total * 4)
    for y in range(height):
        src_y = y if top_origin else height - 1 - y
        for x in range(width):
            src_x = x if not right_origin else width - 1 - x
            r, g, b, a = pixels[src_y * width + src_x]
            o = (y * width + x) * 4
            out[o] = r
            out[o + 1] = g
            out[o + 2] = b
            out[o + 3] = a
    return _rgba_png(width, height, bytes(out))


def convert_tga_to_png(src: str | Path, dst: str | Path) -> int:
    """把 TGA 文件转成 PNG 写到 dst，返回写出的字节数。"""
    data = Path(src).read_bytes()
    png = tga_to_png_bytes(data)
    dst_path = Path(dst)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(png)
    return len(png)
