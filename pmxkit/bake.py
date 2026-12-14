"""四个烘焙文件（rig / expressions / materials / idle）的组装，严格按 PACKER_HANDOFF §3–§6。

字段名与结构以规格为准：
  - rig.json:         version/modelHeight/bones/confidence/unresolved/normalizedAmplitudes
  - expressions.json: version/groups/types/confidence/unresolved（规格 §4 的 9 个语义组）
  - materials.json:   version/items/hidePatterns/matchedHidden
  - idle.json:        version/fps/loop/durationSec/firstFrameClosesLoop/boneTracks/morphTracks

所有位移振幅都从 ``normalizedAmplitudes``（高度的比例）换算；旋转振幅是与高度无关的
固定角度（度）；待机关键帧首尾闭合（各分量差 < 1e-3）才置 loop=true。
"""

from __future__ import annotations

import math
from typing import Any

from .morph import collapse_to_spec_groups
from .semantic import (
    ALL_SEMANTIC_IDS,
    KEY_SEMANTICS,
    MMD_REFERENCE_HEIGHT,
    normalize_text,
)

__all__ = [
    "ALPHA_HIDE_THRESHOLD",
    "DEFAULT_HIDE_PATTERNS",
    "NORMALIZED_AMPLITUDES",
    "IDLE_FPS",
    "IDLE_DURATION_SEC",
    "IDLE_ROTATION_DEGREES",
    "bake_rig",
    "bake_expressions",
    "bake_materials",
    "bake_idle",
]

#: 规格 §5：alpha <= 0.004 的材质默认隐藏
ALPHA_HIDE_THRESHOLD = 0.004
#: 规格 §6 示例默认值（模型无关，见 README）：高度比例
NORMALIZED_AMPLITUDES = {"breath": 0.0020, "sway": 0.0035, "headBob": 0.0010}
#: 默认自动隐藏的材质名子串（与引擎 hide 同口径：NFKC+小写+去分隔符后子串匹配）。
#: PMX 生态里常见的是「影」（2D 影子面）与「輪郭」（描边壳）；英文模型用 shadow/outline。
#: 只输出**真正命中**的 pattern；可用 bake_materials(..., hide_patterns=...) 覆盖。
DEFAULT_HIDE_PATTERNS = ("影", "輪郭", "shadow", "outline")
#: PMX 2.0 规范没有透明标志位；保留位 0x20 若被导出器置位则按「透明标记」处理（规格 §5 措辞）。
MATERIAL_FLAG_TRANSPARENT = 0x20

#: 待机烘焙参数（规格 §6：30 fps / 4 s / 首尾闭合）
IDLE_FPS = 30
IDLE_DURATION_SEC = 4.0
#: 旋转振幅固定角度（度）。centerRoll/upperBodyPitch 取自引擎 STANDARD_MOTION_DEFAULTS；
#: headYaw/headPitch/headRoll 取保守固定值（与模型高度无关，规格不要求按高度缩放）。
IDLE_ROTATION_DEGREES = {
    "centerRoll": 0.9,
    "upperBodyPitch": 0.6,
    "headYaw": 2.0,
    "headPitch": 1.5,
    "headRoll": 1.0,
}
#: 一次眨眼的关键帧（4 s 循环内）。首尾都钉在 0，保证 loop 闭合。
_BLINK_KEYS = [
    [0.0, 0.0],
    [1.20, 0.0],
    [1.26, 1.0],
    [1.38, 0.0],
    [4.0, 0.0],
]


def _warn(warnings: list[str], message: str) -> None:
    if message not in warnings:
        warnings.append(message)


def _clamp01(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return 0.0 if v < 0 else 1.0 if v > 1 else v


def _round(value: float, digits: int = 6) -> float:
    v = round(float(value), digits)
    return 0.0 if v == 0 else v  # 去掉 -0.0


# ─────────────────────────────── rig.json ───────────────────────────────

def bake_rig(resolution: dict, warnings: list[str]) -> dict:
    """规格 §3。所有 122 个语义目标都进 ``bones``（-1 = 未解析/低置信）。

    - ``confidence``：只含已解析到的语义（high/medium/low）；low 也在其中。
    - ``unresolved``：未解析 + ``confidence=low`` 的语义（按字典顺序），
      低置信映射同时写入 warnings（运行时不用）。
    """
    mapping = resolution["map"]
    bones: dict[str, int] = {}
    confidence: dict[str, str] = {}
    unresolved: list[str] = []
    for sem_id in ALL_SEMANTIC_IDS:
        entry = mapping.get(sem_id)
        if entry is None:
            bones[sem_id] = -1
            unresolved.append(sem_id)
            continue
        tier = entry["tier"]
        confidence[sem_id] = tier
        if tier == "low":
            bones[sem_id] = -1
            unresolved.append(sem_id)
            _warn(
                warnings,
                f"[rig] 低置信度骨映射 {sem_id} → 「{entry['name']}」[{entry['index']}]"
                f"（confidence=low, via={entry['via']}, rule={entry['rule'] or '-'}）"
                "不用于运行时，已列入 unresolved",
            )
        else:
            bones[sem_id] = entry["index"]
    structure = resolution["structure"]
    height = float(structure.mesh_height)
    if not math.isfinite(height) or height <= 0:
        height = float(MMD_REFERENCE_HEIGHT)
    height = _round(height, 4)
    for sem_id in KEY_SEMANTICS:
        if bones.get(sem_id, -1) < 0:
            _warn(warnings, f"[rig] 关键骨语义 {sem_id} 未解析（bones=-1）")
    return {
        "version": 1,
        "modelHeight": height,
        "bones": bones,
        "confidence": confidence,
        "unresolved": unresolved,
        "normalizedAmplitudes": dict(NORMALIZED_AMPLITUDES),
    }


# ─────────────────────────────── expressions.json ───────────────────────────────

def bake_expressions(expr_result: dict, warnings: list[str]) -> dict:
    """规格 §4：9 个语义组的折叠结果（见 morph.collapse_to_spec_groups）。"""
    baked = collapse_to_spec_groups(expr_result)
    if not baked["groups"]["blink"]:
        _warn(warnings, "[expressions] 语义组 blink 未解析：手机端不眨眼（合法降级）")
    if not baked["groups"]["mouth"]:
        _warn(warnings, "[expressions] 语义组 mouth 未解析：手机端不做口型（合法降级）")
    if not baked["groups"]["blush"]:
        _warn(warnings, "[expressions] 语义组 blush 未解析（report.coverage.blush=false）")
    return baked


# ─────────────────────────────── materials.json ───────────────────────────────

def _match_hide_patterns(materials: list[Any], patterns: tuple[str, ...] | list[str]):
    matched: set[int] = set()
    matched_patterns: list[str] = []
    normalised = [
        (
            m,
            normalize_text(getattr(m, "name", "")),
            normalize_text(getattr(m, "name_en", "")),
        )
        for m in materials
    ]
    for raw in patterns:
        if not isinstance(raw, str):
            continue
        norm = normalize_text(raw)
        if not norm:
            continue
        hit = False
        for m, name_norm, name_en_norm in normalised:
            if norm in name_norm or norm in name_en_norm:
                matched.add(getattr(m, "index", -1))
                hit = True
        if hit and raw not in matched_patterns:
            matched_patterns.append(raw)
    return matched_patterns, sorted(matched)


def bake_materials(
    model: Any,
    texture_info: dict,
    warnings: list[str],
    errors: list[str] | None = None,
    hide_patterns: tuple[str, ...] | list[str] = DEFAULT_HIDE_PATTERNS,
) -> dict:
    """规格 §5：材质清单 + 默认隐藏规则。

    - ``alpha`` = clamp01(diffuse.a)（6 位小数）。
    - ``alpha <= 0.004`` → ``hiddenByDefault: true`` + ``reason: "alpha<=0.004"``。
    - ``transparent`` = 未隐藏 且（alpha < 1 或 材质 flags 带透明标记 0x20）。
    - ``depthHint`` = transparent ? "transparent" : "opaque"。
    - 主贴图缺失/无法解码（DDS/TGA/未知格式）→ ``fallbackColor = [r, g, b]``（diffuse RGB）。
    - ``hidePatterns`` 只保留真正命中材质的默认 pattern；``matchedHidden`` = 命中材质数。
    """
    entries = texture_info.get("entries", {})
    fallback_indices = texture_info.get("fallbackIndices", set())
    items: list[dict] = []
    for material in list(getattr(model, "materials", []) or []):
        diffuse = getattr(material, "diffuse", (1.0, 1.0, 1.0, 1.0))
        alpha = _clamp01(diffuse[3] if len(diffuse) > 3 else 1.0)
        alpha = _round(alpha, 6)
        hidden = alpha <= ALPHA_HIDE_THRESHOLD
        flag_transparent = bool(
            int(getattr(material, "flags", 0)) & MATERIAL_FLAG_TRANSPARENT
        )
        transparent = (not hidden) and (alpha < 1.0 or flag_transparent)
        item = {
            "index": int(getattr(material, "index", len(items))),
            "name": getattr(material, "name", ""),
            "alpha": alpha,
            "transparent": transparent,
            "hiddenByDefault": hidden,
            "depthHint": "transparent" if transparent else "opaque",
        }
        if hidden:
            item["reason"] = "alpha<=0.004"
        ti = getattr(material, "texture_index", -1)
        if isinstance(ti, int) and ti >= 0 and ti in fallback_indices:
            r = _clamp01(diffuse[0]) if len(diffuse) > 0 else 0.0
            g = _clamp01(diffuse[1]) if len(diffuse) > 1 else 0.0
            b = _clamp01(diffuse[2]) if len(diffuse) > 2 else 0.0
            item["fallbackColor"] = [_round(r, 6), _round(g, 6), _round(b, 6)]
        items.append(item)
        if transparent and alpha < 0.999:
            _warn(
                warnings,
                f"[materials] {getattr(material, 'name', '')} alpha={alpha:g} 走半透明桶",
            )

    materials = list(getattr(model, "materials", []) or [])
    matched_patterns, matched_indices = _match_hide_patterns(materials, hide_patterns)
    return {
        "version": 1,
        "items": items,
        "hidePatterns": matched_patterns,
        "matchedHidden": len(matched_indices),
    }


# ─────────────────────────────── idle.json ───────────────────────────────

def _quat_mul(a: tuple, b: tuple) -> tuple:
    """四元数乘法，顺序 xyzw。"""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _quat_axis(axis: str, angle_rad: float) -> tuple:
    half = angle_rad / 2.0
    s = math.sin(half)
    c = math.cos(half)
    if axis == "x":
        return (s, 0.0, 0.0, c)
    if axis == "y":
        return (0.0, s, 0.0, c)
    return (0.0, 0.0, s, c)


def _quat_normalize(q: tuple) -> tuple:
    n = math.sqrt(sum(v * v for v in q))
    if not math.isfinite(n) or n <= 0:
        return (0.0, 0.0, 0.0, 1.0)
    return tuple(v / n for v in q)


def _idle_times(fps: int = IDLE_FPS, duration: float = IDLE_DURATION_SEC) -> list[float]:
    frames = int(round(fps * duration))
    times = [_round(i / fps) for i in range(frames)]
    times.append(_round(duration))
    return times


def _loop_gap(bone_tracks: list[dict], morph_tracks: list[dict]) -> float:
    """首尾关键帧各分量差的最大绝对值（时间分量除外）。"""
    gap = 0.0
    for track in bone_tracks:
        keys = track["keys"]
        if not keys:
            continue
        first, last = keys[0][1:], keys[-1][1:]
        for a, b in zip(first, last):
            gap = max(gap, abs(a - b))
    for track in morph_tracks:
        keys = track["keys"]
        if not keys:
            continue
        gap = max(gap, abs(keys[0][1] - keys[-1][1]))
    return gap


def bake_idle(rig: dict, warnings: list[str]) -> dict:
    """规格 §6：程序化待机（30 fps / 4 s），位移按 normalizedAmplitudes × modelHeight。"""
    height = rig.get("modelHeight", MMD_REFERENCE_HEIGHT)
    try:
        height = float(height)
    except (TypeError, ValueError):
        height = float(MMD_REFERENCE_HEIGHT)
    if not math.isfinite(height) or height <= 0:
        height = float(MMD_REFERENCE_HEIGHT)
    amplitudes = rig.get("normalizedAmplitudes") or NORMALIZED_AMPLITUDES
    breath = float(amplitudes.get("breath", NORMALIZED_AMPLITUDES["breath"])) * height
    sway = float(amplitudes.get("sway", NORMALIZED_AMPLITUDES["sway"])) * height
    head_bob = float(amplitudes.get("headBob", NORMALIZED_AMPLITUDES["headBob"])) * height
    rot = IDLE_ROTATION_DEGREES
    times = _idle_times()
    duration = IDLE_DURATION_SEC
    tau = math.tau

    center_t: list[list[float]] = []
    center_r: list[list[float]] = []
    upper_t: list[list[float]] = []
    upper_r: list[list[float]] = []
    head_t: list[list[float]] = []
    head_r: list[list[float]] = []
    for t in times:
        phase = tau * t / duration
        s1 = math.sin(phase)
        s2 = math.sin(2.0 * phase)
        # 平移：x 用 sway，y 用 breath / headBob（都是高度比例 × 高度）
        center_t.append(
            [_round(t), _round(sway * s1), _round(breath * s1), 0.0]
        )
        q_center = _quat_axis("z", math.radians(rot["centerRoll"]) * s1)
        center_r.append([_round(t), *(_round(v) for v in _quat_normalize(q_center))])

        upper_t.append([_round(t), 0.0, _round(breath * s1), 0.0])
        q_upper = _quat_axis("x", math.radians(rot["upperBodyPitch"]) * s1)
        upper_r.append([_round(t), *(_round(v) for v in _quat_normalize(q_upper))])

        head_t.append([_round(t), 0.0, _round(head_bob * s1), 0.0])
        q_head = _quat_mul(
            _quat_axis("y", math.radians(rot["headYaw"]) * s1),
            _quat_mul(
                _quat_axis("x", math.radians(rot["headPitch"]) * s2),
                _quat_axis("z", math.radians(rot["headRoll"]) * s1),
            ),
        )
        head_r.append([_round(t), *(_round(v) for v in _quat_normalize(q_head))])

    bone_tracks = [
        {"bone": "center", "channel": "translation", "keys": center_t},
        {"bone": "center", "channel": "rotation", "keys": center_r},
        {"bone": "upperBody", "channel": "translation", "keys": upper_t},
        {"bone": "upperBody", "channel": "rotation", "keys": upper_r},
        {"bone": "head", "channel": "translation", "keys": head_t},
        {"bone": "head", "channel": "rotation", "keys": head_r},
    ]
    morph_tracks = [
        {"morph": "blink", "keys": [[_round(k[0]), _round(k[1])] for k in _BLINK_KEYS]}
    ]

    gap = _loop_gap(bone_tracks, morph_tracks)
    loop = gap < 1e-3
    if not loop:
        _warn(
            warnings,
            f"[idle] 待机首尾关键帧差 {gap:.6f} ≥ 1e-3 → loop=false / "
            "firstFrameClosesLoop=false（运行时会淡出回绑定姿势）",
        )
    return {
        "version": 1,
        "fps": IDLE_FPS,
        "loop": loop,
        "durationSec": IDLE_DURATION_SEC,
        "firstFrameClosesLoop": loop,
        "boneTracks": bone_tracks,
        "morphTracks": morph_tracks,
    }
