"""pmxkit —— PMX 模型分析 + 烘焙包（纯标准库 Python，不依赖 Node / PIL / numpy）。

唯一主接口::

    import pmxkit
    result = pmxkit.analyze(pmx_path)   # str 或 pathlib.Path

返回（契约字段，PACKER_ALIGN_v3 §3 / PACKER_HANDOFF §3–§7、§9、§11）::

    {
      "counts": {...}, "textures": {...},
      "rig": {...}, "expressions": {...}, "materials": {...}, "idle": {...},
      "warnings": [str], "errors": [str],
    }

额外附带的键（只增不改，供打包器 core 使用）：
  - ``"texturePaths"``: 材质主贴图引用、去重后的 PMX 原始引用串（复制进卡的清单）；
  - ``"textureResolved"``: {原始引用串: 磁盘绝对路径}（已找到的贴图；大小写不敏感兜底）；
  - ``"sdef"``: bool（是否存在 SDEF 权重顶点；规格 §9 建议标 sdef:true）。

异常：读文件失败 / 损坏 / 截断 / 不支持的 PMX 一律抛 :class:`PmxError`（也是
``pmxkit.pmx.PmxError``）。``analyze`` 不吞异常。详见 README.md。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import bake as _bake
from . import morph as _morph
from . import pmx as _pmx
from . import semantic as _semantic
from . import textures as _textures
from .bake import (
    ALPHA_HIDE_THRESHOLD,
    DEFAULT_HIDE_PATTERNS,
    IDLE_DURATION_SEC,
    IDLE_FPS,
    IDLE_ROTATION_DEGREES,
    NORMALIZED_AMPLITUDES,
    bake_expressions,
    bake_idle,
    bake_materials,
    bake_rig,
)
from .morph import (
    EXPRESSION_GROUPS,
    NINE_GROUPS,
    REQUIRED_EXPRESSIONS,
    collapse_to_spec_groups,
    expression_summary,
    resolve_expressions,
)
from .pmx import (
    PmxError,
    PmxModel,
    parse_pmx,
    parse_pmx_file,
)
from .semantic import (
    ALL_SEMANTIC_IDS,
    KEY_SEMANTICS,
    MMD_REFERENCE_HEIGHT,
    MMD_STANDARD_VERSION,
    get_standard_info,
    resolve_all,
    split_bone_side,
    normalize_text,
)
from .semantic_data import BONE_SEMANTIC_COUNT, BONE_TARGET_COUNT
from .textures import (
    MAX_TEXTURE_SIDE,
    TEXTURE_BUDGET_BYTES,
    convert_tga_to_png,
    probe_image_dimensions,
    referenced_textures,
    resolve_texture_file,
    scan_textures,
    tga_to_png_bytes,
)

__version__ = "1.0.0"

__all__ = [
    "analyze",
    "list_textures",
    "texture_files",
    "PmxError",
    "parse_pmx",
    "parse_pmx_file",
    "PmxModel",
    "resolve_all",
    "resolve_expressions",
    "get_standard_info",
    "collapse_to_spec_groups",
    "NORMALIZED_AMPLITUDES",
    "DEFAULT_HIDE_PATTERNS",
    "ALPHA_HIDE_THRESHOLD",
    "IDLE_FPS",
    "IDLE_DURATION_SEC",
    "IDLE_ROTATION_DEGREES",
    "MAX_TEXTURE_SIDE",
    "TEXTURE_BUDGET_BYTES",
    "MMD_STANDARD_VERSION",
    "MMD_REFERENCE_HEIGHT",
    "KEY_SEMANTICS",
    "ALL_SEMANTIC_IDS",
    "BONE_SEMANTIC_COUNT",
    "BONE_TARGET_COUNT",
    "EXPRESSION_GROUPS",
    "REQUIRED_EXPRESSIONS",
    "NINE_GROUPS",
    "bake_rig",
    "bake_expressions",
    "bake_materials",
    "bake_idle",
    "expression_summary",
    "normalize_text",
    "split_bone_side",
    "probe_image_dimensions",
    "referenced_textures",
    "resolve_texture_file",
    "scan_textures",
    "tga_to_png_bytes",
    "convert_tga_to_png",
]


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def analyze(pmx_path: str | Path) -> dict:
    """分析 PMX 并返回四个烘焙规格文件的数据（见模块文档）。"""
    path = Path(pmx_path)
    doc = parse_pmx_file(path)
    warnings: list[str] = list(doc.warnings)
    errors: list[str] = []

    counts = doc.counts

    resolution = resolve_all(doc)
    rig = bake_rig(resolution, warnings)

    expr_result = resolve_expressions(doc)
    expressions = bake_expressions(expr_result, warnings)

    texture_info = scan_textures(doc, path.parent, warnings, errors)
    materials = bake_materials(doc, texture_info, warnings, errors)

    idle = bake_idle(rig, warnings)

    if counts["vertices"] > 65535:
        warnings.append(
            f"[pmx] 顶点数 {counts['vertices']} > 65535：不拆 mesh（偏差 D7），"
            "由运行时/适配器处理 32 位索引"
        )
    sdef_count = 0
    if doc.vertices.sdef:
        sdef_count = int(doc.vertices.sdef.get("count", 0))

    return {
        "counts": counts,
        "textures": texture_info["textures"],
        "rig": rig,
        "expressions": expressions,
        "materials": materials,
        "idle": idle,
        "warnings": _dedupe(warnings),
        "errors": _dedupe(errors),
        # ── 契约之外的附加键（只增不改；供打包器复制贴图/写 report）──
        "texturePaths": texture_info["texturePaths"],
        "textureResolved": texture_info["textureResolved"],
        "sdef": bool(sdef_count),
    }


def list_textures(pmx_path: str | Path) -> list[str]:
    """材质主贴图引用的 PMX 原始字符串列表（去重，按 material 顺序）。"""
    doc = parse_pmx_file(Path(pmx_path))
    return [ref["raw"] for ref in referenced_textures(doc)]


def texture_files(pmx_path: str | Path) -> dict[str, str]:
    """{PMX 原始引用串: 磁盘绝对路径}（只含找到的贴图；大小写不敏感兜底）。"""
    path = Path(pmx_path)
    doc = parse_pmx_file(path)
    out: dict[str, str] = {}
    for ref in referenced_textures(doc):
        resolved, _mismatch = resolve_texture_file(path.parent, ref["raw"])
        if resolved is not None:
            out[ref["raw"]] = str(resolved)
    return out
