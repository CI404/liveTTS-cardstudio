"""语义骨映射：从自研引擎 ``src/anim/mmd-standard.js``（v1.0.0）**移植**而来。

运行时**不依赖 Node / JS 文件**：数据表已由 ``tools/extract_js_tables.py`` 提取进
``semantic_data.py``（72 条语义 / 122 个带侧别目标），解析逻辑（别名形态、模糊匹配、
结构回退）逐段移植自 JS。

解析优先级（与引擎一致，``via`` 字段记录命中档）：
  canonical → variant → alias → enfield → fuzzy → structure（另有 geometry-side 补侧别）

置信度分档（与引擎一致）：high ≥ 0.85 / medium ≥ 0.60 / low < 0.60。
``low`` 在本包的 ``bake`` 层会进入 ``rig.unresolved`` 且 ``bones`` 写 -1（运行时不用）。
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, NamedTuple

from .semantic_data import (
    BONE_SEMANTIC_COUNT,
    BONE_TARGET_COUNT,
    DERIVED_WORD_MARKERS,
    KEY_SEMANTICS,
    MMD_BONE_SEMANTICS,
    MMD_REFERENCE_HEIGHT,
    MMD_STANDARD_VERSION,
)

__all__ = [
    "MMD_STANDARD_VERSION",
    "MMD_REFERENCE_HEIGHT",
    "KEY_SEMANTICS",
    "BONE_SEMANTIC_COUNT",
    "BONE_TARGET_COUNT",
    "ALL_SEMANTIC_IDS",
    "Structure",
    "build_structure",
    "resolve_all",
    "infer_bone_by_structure",
    "get_standard_info",
    "normalize_text",
    "split_bone_side",
    "confidence_tier",
    "parse_semantic_id",
    "semantic_id",
]

# ─────────────────────────────── 文本归一化 ───────────────────────────────

_STRIP_CHARS_RE = re.compile(r"[\s\u3000_\-.·・,，、/\\]+")
_SIDE_PREFIX_RE = re.compile(r"^[左右]")
_SIDE_SUFFIX_RE = re.compile(r"[左右]$")
_EN_SIDE_TOKEN_RE = re.compile(r"(^|[\s_\-.])(left|right)(?=$|[\s_\-.]|$)", re.IGNORECASE)
_LEFT_PREFIX_RE = re.compile(r"^left", re.IGNORECASE)
_RIGHT_PREFIX_RE = re.compile(r"^right", re.IGNORECASE)
_LEFT_SUFFIX_RE = re.compile(r"left$", re.IGNORECASE)
_RIGHT_SUFFIX_RE = re.compile(r"right$", re.IGNORECASE)
_SINGLE_END_RE = re.compile(r"(^|[._\-\s])([lr])$", re.IGNORECASE)
_SINGLE_START_RE = re.compile(r"^([lr])([._\-\s])", re.IGNORECASE)
_SINGLE_HEAD_RE = re.compile(r"^([lr])", re.IGNORECASE)
_CAMEL_SIDE_RE = re.compile(r"[a-z]([LR])$")
_CORE_TRIM_RE = re.compile(r"^[\s\u3000_\-.]+|[\s\u3000_\-.]+$")


def normalize_text(value: Any) -> str:
    """与 mmd-standard.js 同口径：NFKC + 小写 + 去空白/分隔符（不统一左右）。"""
    if not isinstance(value, str):
        return ""
    return _STRIP_CHARS_RE.sub("", unicodedata.normalize("NFKC", value).lower()).strip()


class SideSplit(NamedTuple):
    side: str | None
    core: str
    core_raw: str
    side_style: str


def split_bone_side(raw_name: Any) -> SideSplit:
    """把带侧别的骨名拆成 (side, core)；覆盖 左腕 / 腕.L / L_Arm / RightElbow 等写法。"""
    raw = raw_name if isinstance(raw_name, str) else ""
    if not raw:
        return SideSplit(None, "", "", "")
    s = unicodedata.normalize("NFKC", raw).strip()
    side: str | None = None
    style = ""
    if _SIDE_PREFIX_RE.match(s):
        side = "L" if s[0] == "左" else "R"
        s = s[1:]
        style = "cjk-prefix"
    elif _SIDE_SUFFIX_RE.search(s):
        side = "L" if s[-1] == "左" else "R"
        s = s[:-1]
        style = "cjk-suffix"
    else:
        token = _EN_SIDE_TOKEN_RE.search(s)
        if token:
            side = "L" if token.group(2).lower() == "left" else "R"
            s = s[:token.start()] + " " + s[token.end():]
            style = "en-token"
        elif _LEFT_PREFIX_RE.match(s):
            side = "L"
            s = s[4:]
            style = "en-prefix"
        elif _RIGHT_PREFIX_RE.match(s):
            side = "R"
            s = s[5:]
            style = "en-prefix"
        elif _LEFT_SUFFIX_RE.search(s):
            side = "L"
            s = s[:-4]
            style = "en-suffix"
        elif _RIGHT_SUFFIX_RE.search(s):
            side = "R"
            s = s[:-5]
            style = "en-suffix"
        else:
            single = _SINGLE_END_RE.search(s) or _SINGLE_START_RE.search(s)
            if single:
                is_head = bool(_SINGLE_HEAD_RE.match(s))
                ch = s[0] if is_head else s[-1]
                side = "L" if ch.lower() == "l" else "R"
                s = s[1:] if is_head else s[:-1]
                style = "single-token"
            else:
                camel = _CAMEL_SIDE_RE.search(s)
                if camel:
                    side = camel.group(1)
                    s = s[:-1]
                    style = "camel"
    core_raw = _CORE_TRIM_RE.sub("", s)
    return SideSplit(side, normalize_text(core_raw), core_raw, style)


def normalize_bone_name(value: Any) -> str:
    return normalize_text(value)


def confidence_tier(confidence: Any) -> str:
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        c = 0.0
    if not math.isfinite(c):
        c = 0.0
    if c >= 0.85:
        return "high"
    if c >= 0.6:
        return "medium"
    return "low"


# ─────────────────────────────── 语义表 / 形态表 ───────────────────────────────

SIDE_TOKENS = {
    "L": {"jp": "左", "cn": "左", "en": "l", "word": "left", "romaji": "hidari"},
    "R": {"jp": "右", "cn": "右", "en": "r", "word": "right", "romaji": "migi"},
}


class Form(NamedTuple):
    raw: str
    norm: str
    via: str
    lang: str


def _build_forms_for(entry: dict, side: str) -> list[Form]:
    forms: list[Form] = []
    seen: set[str] = set()

    def push(raw: Any, via: str, lang: str) -> None:
        if not isinstance(raw, str) or not raw:
            return
        norm = normalize_text(raw)
        if not norm or norm in seen:
            return
        seen.add(norm)
        forms.append(Form(raw, norm, via, lang))

    if side == "center":
        push(entry["jp"], "canonical", "jp")
        for v in entry["variants"]:
            push(v, "variant", "jp")
        for en in entry["en"]:
            push(en, "alias", "en")
        for cn in entry["cn"]:
            push(cn, "alias", "cn")
        for r in entry["romaji"]:
            push(r, "alias", "romaji")
        return forms

    t = SIDE_TOKENS[side]
    upper = side
    lower = side.lower()
    push(t["jp"] + entry["jp"], "canonical", "jp")
    for v in entry["variants"]:
        push(t["jp"] + v, "variant", "jp")
    push(f"{entry['jp']}.{upper}", "variant", "jp")
    push(f"{entry['jp']}_{upper}", "variant", "jp")
    for en in entry["en"]:
        compact = re.sub(r"\s+", "", en)
        push(en, "alias", "en")
        push(f"{en}_{lower}", "alias", "en")
        push(f"{en}.{lower}", "alias", "en")
        push(f"{lower}_{en}", "alias", "en")
        push(f"{lower} {en}", "alias", "en")
        push(f"{en} {lower}", "alias", "en")
        push(f"{t['word']} {en}", "alias", "en")
        push(f"{t['word']}{compact}", "alias", "en")
        push(f"{compact}{t['word']}", "alias", "en")
    for cn in entry["cn"]:
        push(t["cn"] + cn, "alias", "cn")
        push(cn + t["cn"], "alias", "cn")
    for r in entry["romaji"]:
        push(f"{t['romaji']}{r}", "alias", "romaji")
        push(f"{r}_{lower}", "alias", "romaji")
        push(f"{r} {t['word']}", "alias", "romaji")
    return forms


class SemanticSpec(NamedTuple):
    entry: dict
    side: str
    forms: list[Form]
    sem_id: str


BONE_SEMANTIC_BY_ID = {entry["id"]: entry for entry in MMD_BONE_SEMANTICS}
ALL_SEMANTIC_IDS: list[str] = []
SEMANTIC_FORMS: dict[str, SemanticSpec] = {}
for _entry in MMD_BONE_SEMANTICS:
    if _entry["side"] == "both":
        for _side in ("L", "R"):
            _sid = f"{_entry['id']}.{_side}"
            ALL_SEMANTIC_IDS.append(_sid)
            SEMANTIC_FORMS[_sid] = SemanticSpec(
                _entry, _side, _build_forms_for(_entry, _side), _sid
            )
    else:
        ALL_SEMANTIC_IDS.append(_entry["id"])
        SEMANTIC_FORMS[_entry["id"]] = SemanticSpec(
            _entry, "center", _build_forms_for(_entry, "center"), _entry["id"]
        )


def parse_semantic_id(sem_id: Any) -> dict | None:
    """``'arm.L'`` → ``{base_id:'arm', side:'L', semantic: entry}``。"""
    if not isinstance(sem_id, str) or not sem_id:
        return None
    dot = sem_id.rfind(".")
    if dot > 0:
        base = sem_id[:dot]
        side = sem_id[dot + 1:]
        if side in ("L", "R") and base in BONE_SEMANTIC_BY_ID:
            return {"base_id": base, "side": side, "semantic": BONE_SEMANTIC_BY_ID[base]}
    semantic = BONE_SEMANTIC_BY_ID.get(sem_id)
    if semantic is None:
        return None
    return {
        "base_id": sem_id,
        "side": "L" if semantic["side"] == "both" else "center",
        "semantic": semantic,
    }


def semantic_id(base_id: str, side: str | None = None) -> str | None:
    semantic = BONE_SEMANTIC_BY_ID.get(base_id)
    if semantic is None:
        return None
    if semantic["side"] != "both":
        return base_id
    if side in ("L", "R"):
        return f"{base_id}.{side}"
    return f"{base_id}.L"


# ─────────────────────────────── 结构分析 ───────────────────────────────

_EPS = 1e-6
_DERIVED_SUFFIX_RE = re.compile(
    r"(?:[^\x00-\x7f]|[._\-\s])(?:d|p|c|ex|ik|2|3|4|5|6)$"
)


def _finite(value: Any, fallback: float = 0.0) -> float:
    if isinstance(value, bool):
        return fallback
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else fallback
    return fallback


def _clamp01(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return 0.0 if value < 0 else 1.0 if value > 1 else value


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _bone_name(bone: Any) -> str:
    v = _attr(bone, "name", None)
    return v if isinstance(v, str) else ""


def _bone_name_en(bone: Any) -> str:
    v = _attr(bone, "name_en", None)
    if v is None:
        v = _attr(bone, "nameEn", None)
    return v if isinstance(v, str) else ""


def _bone_parent(bone: Any) -> int:
    v = _attr(bone, "parent_index", None)
    if v is None:
        v = _attr(bone, "parentIndex", None)
    if isinstance(v, bool) or not isinstance(v, int):
        return -1
    return v


def _bone_position(bone: Any) -> Any:
    v = _attr(bone, "position", None)
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        return v
    return (0, 0, 0)


def is_derived_name(raw_name: Any) -> bool:
    """派生骨（先 / 2 / D / P / 捩 / IK …）在模糊匹配里不许顶替基础语义。"""
    if not isinstance(raw_name, str) or not raw_name:
        return False
    s = unicodedata.normalize("NFKC", raw_name).lower()
    s = re.sub(r"[\s_\-.]", "", s)
    if not s:
        return False
    for marker in DERIVED_WORD_MARKERS:
        if s.endswith(normalize_text(marker)):
            return True
    return bool(_DERIVED_SUFFIX_RE.search(unicodedata.normalize("NFKC", raw_name).lower()))


class Pair(NamedTuple):
    L: int
    R: int
    nx: float
    ny: float
    nz: float
    parent_l: int
    parent_r: int
    child_count: int


class Structure:
    """绑定姿势结构分析结果（buildStructure 的移植）。"""

    def __init__(self, model: Any):
        bones = _attr(model, "bones", None) or []
        if isinstance(bones, dict):
            bones = list(bones.values())
        self.model = model
        self.bones = list(bones)
        n = len(self.bones)
        self.count = n

        parent = [-1] * n
        children: list[list[int]] = [[] for _ in range(n)]
        px = [0.0] * n
        py = [0.0] * n
        pz = [0.0] * n
        names: list[str] = []
        names_en: list[str] = []
        for i, bone in enumerate(self.bones):
            name = _bone_name(bone)
            names.append(name)
            names_en.append(_bone_name_en(bone))
            p = _bone_position(bone)
            px[i] = _finite(p[0])
            py[i] = _finite(p[1])
            pz[i] = _finite(p[2])
            pa = _bone_parent(bone)
            if pa >= n or pa < -1:
                pa = -1
            parent[i] = pa
            if pa >= 0:
                children[pa].append(i)
        self.names = names
        self.names_en = names_en
        self.parent = parent
        self.children = children

        # 深度（坏文件可能有环：带环保护，最多 n 步）
        depth = [0] * n
        for i in range(n):
            d = 0
            cur = parent[i]
            guard = 0
            while cur >= 0 and guard < n:
                guard += 1
                d += 1
                cur = parent[cur]
            depth[i] = d
        self.depth = depth

        # 骨骼包围盒
        if n:
            xs = px
            ys = py
            zs = pz
            bx_min, bx_max = min(xs), max(xs)
            by_min, by_max = min(ys), max(ys)
            bz_min, bz_max = min(zs), max(zs)
        else:
            bx_min = bx_max = by_min = by_max = bz_min = bz_max = 0.0
        if not (bx_max > bx_min):
            bx_min, bx_max = -1.0, 1.0
        if not (by_max > by_min):
            by_min, by_max = 0.0, MMD_REFERENCE_HEIGHT
        if not (bz_max > bz_min):
            bz_min, bz_max = -1.0, 1.0
        height_bone = by_max - by_min
        cx = (bx_min + bx_max) / 2.0
        nx = [(px[i] - cx) / height_bone for i in range(n)]
        ny = [(py[i] - by_min) / height_bone for i in range(n)]
        nz = [pz[i] / height_bone for i in range(n)]
        self.px, self.py, self.pz = px, py, pz
        self.nx, self.ny, self.nz = nx, ny, nz

        # 网格包围盒（振幅归一化基准）：只统计被面引用的顶点
        mesh_min_y, mesh_max_y = by_min, by_max
        mesh_min_x, mesh_max_x = bx_min, bx_max
        mesh_min_z, mesh_max_z = bz_min, bz_max
        mesh_count = 0
        positions = _attr(model, "positions", None)
        vertex_count = _attr(model, "vertex_count", None)
        if vertex_count is None:
            vertex_count = _attr(model, "vertexCount", 0)
        if not isinstance(vertex_count, int) or isinstance(vertex_count, bool):
            vertex_count = 0
        faces = _attr(model, "faces", None)
        if positions is not None and len(positions) >= 3 and vertex_count > 0:
            vc = min(vertex_count, len(positions) // 3)
            used = None
            if faces is not None and len(faces) >= 3:
                used = bytearray(vc)
                for index in faces:
                    if 0 <= index < vc:
                        used[index] = 1
            x0 = y0 = z0 = math.inf
            x1 = y1 = z1 = -math.inf
            for v in range(vc):
                if used is not None and not used[v]:
                    continue
                x = positions[v * 3]
                y = positions[v * 3 + 1]
                z = positions[v * 3 + 2]
                if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                    continue
                mesh_count += 1
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
                if z < z0:
                    z0 = z
                if z > z1:
                    z1 = z
            if mesh_count > 0 and y1 > y0:
                mesh_min_y, mesh_max_y = y0, y1
                mesh_min_x, mesh_max_x = x0, x1
                mesh_min_z, mesh_max_z = z0, z1
        height_mesh = mesh_max_y - mesh_min_y
        height = height_bone if height_bone > _EPS else MMD_REFERENCE_HEIGHT
        mesh_height = height_mesh if height_mesh > _EPS else height
        self.height_bone = height_bone
        self.height_mesh = height_mesh
        self.height = height
        self.mesh_height = mesh_height
        self.bone_bounds = {
            "min_x": bx_min, "max_x": bx_max, "min_y": by_min,
            "max_y": by_max, "min_z": bz_min, "max_z": bz_max,
        }
        self.mesh_bounds = {
            "min_x": mesh_min_x, "max_x": mesh_max_x, "min_y": mesh_min_y,
            "max_y": mesh_max_y, "min_z": mesh_min_z, "max_z": mesh_max_z,
            "count": mesh_count,
        }

        # 子树统计（按深度从深到浅累积）
        order = sorted(range(n), key=lambda i: depth[i], reverse=True)
        desc_count = [0] * n
        sub_max_y = list(ny)
        sub_min_y = list(ny)
        sub_max_abs_x = [abs(v) for v in nx]
        child_count = [len(children[i]) for i in range(n)]
        for i in order:
            p = parent[i]
            if p < 0:
                continue
            desc_count[p] += desc_count[i] + 1
            if sub_max_y[i] > sub_max_y[p]:
                sub_max_y[p] = sub_max_y[i]
            if sub_min_y[i] < sub_min_y[p]:
                sub_min_y[p] = sub_min_y[i]
            if sub_max_abs_x[i] > sub_max_abs_x[p]:
                sub_max_abs_x[p] = sub_max_abs_x[i]
        self.desc_count = desc_count
        self.sub_max_y = sub_max_y
        self.sub_min_y = sub_min_y
        self.sub_max_abs_x = sub_max_abs_x
        self.child_count = child_count

        # 左右镜像对（+X = 左），容差 1.5% 高
        tol = 0.015
        pair_of = [-1] * n
        pairs: list[Pair] = []
        for i in range(n):
            if nx[i] <= 0.004:
                continue
            best = -1
            best_err = math.inf
            for j in range(n):
                if nx[j] >= -0.004:
                    continue
                ex = abs(nx[i] + nx[j])
                if ex > tol:
                    continue
                ey = abs(ny[i] - ny[j])
                if ey > tol:
                    continue
                ez = abs(nz[i] - nz[j])
                if ez > tol:
                    continue
                signature = (
                    abs(child_count[i] - child_count[j]) * 0.04
                    + abs(desc_count[i] - desc_count[j]) * 0.0008
                    + abs(depth[i] - depth[j]) * 0.01
                )
                err = ex + ey + ez + signature
                if err < best_err:
                    best_err = err
                    best = j
            if best >= 0:
                pair_of[i] = best
                pair_of[best] = i
                pairs.append(
                    Pair(
                        L=i,
                        R=best,
                        nx=(nx[i] + abs(nx[best])) / 2.0,
                        ny=(ny[i] + ny[best]) / 2.0,
                        nz=(nz[i] + nz[best]) / 2.0,
                        parent_l=parent[i],
                        parent_r=parent[best],
                        child_count=child_count[i] + child_count[best],
                    )
                )
        self.pair_of = pair_of
        self.pairs = pairs

        top_bone = -1
        top_y = -math.inf
        for i in range(n):
            if ny[i] > top_y:
                top_y = ny[i]
                top_bone = i
        self.top_bone = top_bone
        self.inferred: dict[str, Any] = {}

    # ── 基础工具 ──
    def core_of_bone(self, index: int) -> str:
        return split_bone_side(self.names[index] if 0 <= index < self.count else "").core

    def is_near_axis(self, index: int, limit: float = 0.04) -> bool:
        return abs(self.nx[index]) <= limit

    def ancestor_path(self, start: int, to: int, limit: int = 64) -> list[int]:
        out: list[int] = []
        cur = start
        guard = 0
        while cur >= 0 and cur != to and guard < limit:
            guard += 1
            out.append(cur)
            cur = self.parent[cur]
        return out

    def spine_to_top(self) -> list[int]:
        n = self.count
        roots = [i for i in range(n) if self.parent[i] < 0]
        if not roots:
            return []
        start = roots[0]
        best_span = -1
        for r in roots:
            span = self.desc_count[r]
            if span > best_span:
                best_span = span
                start = r
        chain = [start]
        cur = start
        for _ in range(24):
            nxt = -1
            best = -math.inf
            for child in self.children[cur]:
                score = (
                    self.sub_max_y[child] * 4
                    - abs(self.nx[child]) * 2
                    - self.depth[child] * 0.001
                )
                if score > best:
                    best = score
                    nxt = child
            if nxt < 0:
                break
            if self.sub_max_y[nxt] < self.ny[cur] - 0.02:
                break
            chain.append(nxt)
            cur = nxt
            if self.ny[cur] > 0.97:
                break
        return chain

    # ── 结构回退规则 ──
    def infer_eye_pair(self) -> dict | None:
        if "eyePair" in self.inferred:
            return self.inferred["eyePair"]
        best = None
        for pair in self.pairs:
            if pair.nx < 0.006 or pair.nx > 0.13:
                continue
            if pair.ny < 0.5:
                continue
            pl = self.parent[pair.L]
            pr = self.parent[pair.R]
            if pl != pr or pl < 0:
                continue
            if abs(self.nx[pl]) > 0.06:
                continue
            score = (
                (pair.ny - 0.5) * 2
                - pair.nx * 2
                - min(4, pair.child_count) * 0.1
                + min(12, self.depth[pl]) * 0.08
                + min(10, self.child_count[pl]) * 0.03
                + (0.45 if pair.nz < -0.008 else 0.0)
            )
            if best is None or score > best["score"]:
                best = {"left": pair.L, "right": pair.R, "parent": pl, "score": score}
        if best is None:
            self.inferred["eyePair"] = None
            return None
        confidence = _clamp01(0.55 + best["score"] * 0.2)
        out = {
            "left": best["left"],
            "right": best["right"],
            "parent": best["parent"],
            "confidence": min(0.8, confidence),
            "rule": "mirror-face-pair",
        }
        self.inferred["eyePair"] = out
        return out

    def infer_head(self) -> dict | None:
        if "head" in self.inferred:
            return self.inferred["head"]
        eye_pair = self.infer_eye_pair()
        if eye_pair and eye_pair["parent"] >= 0:
            out = {"index": eye_pair["parent"], "confidence": 0.72, "rule": "eye-pair-parent"}
            self.inferred["head"] = out
            return out
        spine = self.spine_to_top()
        best = -1
        best_score = -math.inf
        for index in spine:
            if self.ny[index] < 0.7:
                continue
            if self.child_count[index] < 1:
                continue
            pair_children = sum(
                1 for child in self.children[index] if self.pair_of[child] >= 0
            )
            score = (
                self.ny[index] * 2
                + pair_children * 0.1
                + self.child_count[index] * 0.02
            )
            if score > best_score:
                best_score = score
                best = index
        if best < 0:
            fallback = -1
            for i in range(self.count):
                if not self.is_near_axis(i, 0.08):
                    continue
                if self.child_count[i] < 1:
                    continue
                if fallback < 0 or self.ny[i] > self.ny[fallback]:
                    fallback = i
            best = fallback
        if best < 0:
            self.inferred["head"] = None
            return None
        out = {"index": best, "confidence": 0.5, "rule": "spine-top-with-children"}
        self.inferred["head"] = out
        return out

    def infer_center(self) -> dict | None:
        if "center" in self.inferred:
            return self.inferred["center"]
        best = -1
        best_score = -math.inf
        for i in range(self.count):
            if abs(self.nx[i]) > 0.03:
                continue
            if abs(self.nz[i]) > 0.12:
                continue
            y = self.ny[i]
            if y < 0.08 or y > 0.7:
                continue
            if self.sub_max_y[i] < y + 0.15:
                continue
            if self.sub_min_y[i] > y - 0.1:
                continue
            span = self.sub_max_y[i] - self.sub_min_y[i]
            score = (
                (1 - self.depth[i] * 0.08)
                + span * 0.5
                - abs(y - 0.42) * 0.4
            )
            if score > best_score:
                best_score = score
                best = i
        if best < 0:
            fallback_score = -math.inf
            for i in range(self.count):
                if abs(self.nx[i]) > 0.04:
                    continue
                if self.desc_count[i] < 2:
                    continue
                y = self.ny[i]
                if y < 0.1 or y > 0.72:
                    continue
                score = (
                    min(1.0, self.desc_count[i] / 8.0) * 0.6
                    - self.depth[i] * 0.05
                    - abs(y - 0.45) * 0.4
                )
                if score > fallback_score:
                    fallback_score = score
                    best = i
            if best >= 0:
                out = {"index": best, "confidence": 0.42, "rule": "axis-subtree-root"}
                self.inferred["center"] = out
                return out
        if best < 0:
            self.inferred["center"] = None
            return None
        out = {
            "index": best,
            "confidence": _clamp01(0.5 + best_score * 0.12),
            "rule": "axis-branch-root",
        }
        self.inferred["center"] = out
        return out

    def torso_path(self, center_index: int, head_index: int) -> list[int]:
        if center_index < 0 or head_index < 0:
            return []
        path = self.ancestor_path(head_index, center_index)
        path.append(center_index)
        path.reverse()
        return path

    def infer_neck(self) -> dict | None:
        if "neck" in self.inferred:
            return self.inferred["neck"]
        head = self.infer_head()
        if not head:
            self.inferred["neck"] = None
            return None
        parent = self.parent[head["index"]]
        if (
            parent >= 0
            and self.is_near_axis(parent, 0.06)
            and self.ny[parent] > self.ny[head["index"]] - 0.2
        ):
            out = {"index": parent, "confidence": 0.68, "rule": "head-parent"}
            self.inferred["neck"] = out
            return out
        center = self.infer_center()
        path = self.torso_path(center["index"] if center else -1, head["index"])
        threshold = self.ny[center["index"]] + 0.15 if center else 0.5
        candidates = [
            i for i in path if i != head["index"] and self.ny[i] > threshold
        ]
        if not candidates:
            self.inferred["neck"] = None
            return None
        candidates.sort(key=lambda i: self.ny[i], reverse=True)
        out = {"index": candidates[0], "confidence": 0.5, "rule": "path-below-head"}
        self.inferred["neck"] = out
        return out

    def pick_by_ratio(
        self, center_index: int, head_index: int, target: float, exclude: tuple | list = ()
    ) -> dict | None:
        if center_index < 0 or head_index < 0:
            return None
        path = self.torso_path(center_index, head_index)
        if len(path) < 3:
            return None
        y0 = self.ny[center_index]
        y1 = self.ny[head_index]
        if not (y1 > y0 + 0.05):
            return None
        best = -1
        best_err = math.inf
        for index in path:
            if index == center_index or index == head_index:
                continue
            if index in exclude:
                continue
            ratio = (self.ny[index] - y0) / (y1 - y0)
            err = abs(ratio - target)
            if err < best_err:
                best_err = err
                best = index
        if best < 0:
            return None
        return {"index": best, "err": best_err}

    def infer_upper_body(self) -> dict | None:
        if "upperBody" in self.inferred:
            return self.inferred["upperBody"]
        center = self.infer_center()
        head = self.infer_head()
        picked = self.pick_by_ratio(
            center["index"] if center else -1, head["index"] if head else -1, 0.42
        )
        if not picked:
            self.inferred["upperBody"] = None
            return None
        out = {
            "index": picked["index"],
            "confidence": 0.65 if picked["err"] < 0.12 else 0.5,
            "rule": "torso-ratio-0.42",
        }
        self.inferred["upperBody"] = out
        return out

    def infer_upper_body2(self) -> dict | None:
        if "upperBody2" in self.inferred:
            return self.inferred["upperBody2"]
        center = self.infer_center()
        head = self.infer_head()
        upper = self.infer_upper_body()
        if not center or not head or not upper:
            self.inferred["upperBody2"] = None
            return None
        picked = self.pick_by_ratio(
            upper["index"], head["index"], 0.45, [upper["index"]]
        )
        if not picked:
            self.inferred["upperBody2"] = None
            return None
        out = {"index": picked["index"], "confidence": 0.55, "rule": "torso-ratio-chest"}
        self.inferred["upperBody2"] = out
        return out

    def infer_upper_body3(self) -> dict | None:
        if "upperBody3" in self.inferred:
            return self.inferred["upperBody3"]
        upper = self.infer_upper_body()
        upper2 = self.infer_upper_body2()
        if not upper or not upper2:
            self.inferred["upperBody3"] = None
            return None
        if self.parent[upper2["index"]] == upper["index"]:
            self.inferred["upperBody3"] = None
            return None
        cur = self.parent[upper2["index"]]
        guard = 0
        while cur >= 0 and cur != upper["index"] and guard < 8:
            guard += 1
            if self.child_count[cur] >= 1:
                out = {"index": cur, "confidence": 0.5, "rule": "between-upperbody"}
                self.inferred["upperBody3"] = out
                return out
            cur = self.parent[cur]
        self.inferred["upperBody3"] = None
        return None

    def infer_arm_chain(self, side: str) -> dict | None:
        key = "armChainL" if side == "L" else "armChainR"
        if key in self.inferred:
            return self.inferred[key]
        center = self.infer_center()
        head = self.infer_head()
        y0 = self.ny[center["index"]] if center else 0.42
        y1 = self.ny[head["index"]] if head else 0.85
        span = max(0.1, y1 - y0)

        def ratio_of(index: int) -> float:
            return (self.ny[index] - y0) / span

        arm_pair = None
        arm_score = math.inf
        for pair in self.pairs:
            if pair.nx < 0.025 or pair.nx > 0.12:
                continue
            ratio = ratio_of(pair.L)
            if ratio < 0.55 or ratio > 1.05:
                continue
            if self.sub_max_abs_x[pair.L] < 0.15:
                continue
            if pair.child_count < 1:
                continue
            score = abs(pair.nx - 0.065) * 2 + abs(ratio - 0.82)
            if score < arm_score:
                arm_score = score
                arm_pair = pair
        if arm_pair is None:
            for pair in self.pairs:
                ratio = ratio_of(pair.L)
                if ratio < 0.5 or ratio > 1.1:
                    continue
                if self.sub_max_abs_x[pair.L] < 0.12:
                    continue
                score = abs(ratio - 0.8) + abs(pair.nx - 0.06)
                if score < arm_score:
                    arm_score = score
                    arm_pair = pair
        if arm_pair is None:
            self.inferred[key] = None
            return None
        arm = arm_pair.L if side == "L" else arm_pair.R

        chain: list[int] = []
        cur = arm
        guard_path: list[int] = []
        while cur >= 0 and len(guard_path) < 12:
            guard_path.append(cur)
            nxt = -1
            best = -math.inf
            for child in self.children[cur]:
                gap = math.dist(
                    (self.px[child], self.py[child], self.pz[child]),
                    (self.px[cur], self.py[cur], self.pz[cur]),
                ) / self.height_bone
                if gap < 0.02:
                    continue
                score = (
                    self.sub_max_abs_x[child] * 2 + (self.ny[arm] - self.ny[child])
                )
                if score > best:
                    best = score
                    nxt = child
            if nxt < 0:
                break
            if self.sub_max_abs_x[nxt] < self.sub_max_abs_x[cur] * 0.9:
                break
            cur = nxt
        chain.extend(guard_path)
        elbow = -1
        wrist = -1
        elbow_err = math.inf
        wrist_err = math.inf
        for index in chain:
            if index == arm:
                continue
            nxv = abs(self.nx[index])
            ratio = ratio_of(index)
            e_err = abs(nxv - 0.16) * 2 + abs(ratio - 0.68)
            if e_err < elbow_err:
                elbow_err = e_err
                elbow = index
            w_err = abs(nxv - 0.24) * 2 + abs(ratio - 0.5)
            if w_err < wrist_err:
                wrist_err = w_err
                wrist = index
        if elbow >= 0 and wrist >= 0:
            if chain.index(wrist) < chain.index(elbow):
                wrist = -1
        out = {
            "arm": arm,
            "elbow": elbow if elbow >= 0 else -1,
            "wrist": wrist if wrist >= 0 else -1,
            "confidence": _clamp01(0.62 - arm_score * 0.1),
            "rule": "mirror-arm-chain",
        }
        self.inferred[key] = out
        return out

    def infer_leg_chain(self, side: str) -> dict | None:
        key = "legChainL" if side == "L" else "legChainR"
        if key in self.inferred:
            return self.inferred[key]
        center = self.infer_center()
        y0 = self.ny[center["index"]] if center else 0.42
        leg_target = _clamp01(y0 + 0.1)
        leg_pair = None
        leg_score = math.inf
        for pair in self.pairs:
            if pair.nx < 0.012 or pair.nx > 0.14:
                continue
            if pair.ny < 0.25 or pair.ny > 0.78:
                continue
            if self.sub_min_y[pair.L] > 0.2:
                continue
            if pair.child_count < 1:
                continue
            depth_penalty = min(6, self.depth[pair.L]) * 0.015
            score = (
                abs(pair.nx - 0.045) * 1.5
                + abs(pair.ny - leg_target) * 0.6
                + depth_penalty
            )
            if score < leg_score:
                leg_score = score
                leg_pair = pair
        if leg_pair is None:
            for pair in self.pairs:
                if self.sub_min_y[pair.L] > 0.2:
                    continue
                if pair.nx < 0.01 or pair.nx > 0.2:
                    continue
                score = abs(pair.nx - 0.05) + abs(pair.ny - leg_target) * 0.6
                if score < leg_score:
                    leg_score = score
                    leg_pair = pair
        if leg_pair is None:
            self.inferred[key] = None
            return None
        leg = leg_pair.L if side == "L" else leg_pair.R

        chain = [leg]
        cur = leg
        for _ in range(10):
            nxt = -1
            best = -math.inf
            pass_through = -1
            pass_depth = -1
            for child in self.children[cur]:
                gap = math.dist(
                    (self.px[child], self.py[child], self.pz[child]),
                    (self.px[cur], self.py[cur], self.pz[cur]),
                ) / self.height_bone
                if gap < 0.02:
                    if self.desc_count[child] > pass_depth:
                        pass_depth = self.desc_count[child]
                        pass_through = child
                    continue
                if self.ny[child] > self.ny[cur] - 0.03:
                    continue
                score = -self.sub_min_y[child] * 2 - abs(self.nx[child]) * 0.5
                if score > best:
                    best = score
                    nxt = child
            if nxt < 0:
                if pass_through < 0:
                    break
                cur = pass_through
                continue
            if self.sub_min_y[nxt] > self.ny[cur] - 0.02:
                break
            chain.append(nxt)
            cur = nxt
        knee = chain[1] if len(chain) > 1 else -1
        ankle = chain[2] if len(chain) > 2 else -1
        toe = chain[3] if len(chain) > 3 else -1
        out = {
            "leg": leg,
            "knee": knee,
            "ankle": ankle,
            "toe": toe,
            "confidence": _clamp01(0.66 - leg_score * 0.1),
            "rule": "mirror-leg-chain",
        }
        self.inferred[key] = out
        return out

    def infer_lower_body(self) -> dict | None:
        if "lowerBody" in self.inferred:
            return self.inferred["lowerBody"]
        left = self.infer_leg_chain("L")
        right = self.infer_leg_chain("R")
        if not left or not right:
            self.inferred["lowerBody"] = None
            return None
        ancestors: set[int] = set()
        cur = left["leg"]
        guard = 0
        while cur >= 0 and guard < 32:
            guard += 1
            ancestors.add(cur)
            cur = self.parent[cur]
        cur = right["leg"]
        guard = 0
        common = -1
        while cur >= 0 and guard < 32:
            guard += 1
            if cur in ancestors:
                common = cur
                break
            cur = self.parent[cur]
        if common < 0:
            self.inferred["lowerBody"] = None
            return None
        out = {"index": common, "confidence": 0.58, "rule": "leg-branch-parent"}
        self.inferred["lowerBody"] = out
        return out

    def infer_mouth_jaw(self, which: str) -> dict | None:
        key = "jaw" if which == "jaw" else "mouth"
        if key in self.inferred:
            return self.inferred[key]
        head = self.infer_head()
        if not head:
            self.inferred[key] = None
            return None
        candidates = [
            child
            for child in self.children[head["index"]]
            if abs(self.nx[child]) <= 0.035
            and self.ny[child] <= self.ny[head["index"]]
        ]
        if not candidates:
            self.inferred[key] = None
            return None
        candidates.sort(key=lambda i: self.ny[i])
        index = candidates[0] if which == "jaw" else candidates[-1]
        out = {"index": index, "confidence": 0.4, "rule": "head-child-low"}
        self.inferred[key] = out
        return out

    def infer_both_eyes(self) -> dict | None:
        if "bothEyes" in self.inferred:
            return self.inferred["bothEyes"]
        head = self.infer_head()
        if not head:
            self.inferred["bothEyes"] = None
            return None
        best = -1
        best_score = -math.inf
        for child in self.children[head["index"]]:
            if abs(self.nx[child]) > 0.03:
                continue
            if self.ny[child] < 0.75:
                continue
            score = self.child_count[child] * 0.2 + self.ny[child]
            if score > best_score:
                best_score = score
                best = child
        out = (
            {"index": best, "confidence": 0.5, "rule": "head-central-face"}
            if best >= 0
            else None
        )
        self.inferred["bothEyes"] = out
        return out

    def infer_single_eye(self, side: str) -> dict | None:
        pair = self.infer_eye_pair()
        if not pair:
            return None
        return {
            "index": pair["left"] if side == "L" else pair["right"],
            "confidence": max(0.4, pair["confidence"] - 0.05),
            "rule": "mirror-face-pair",
        }

    def infer_bone_by_structure(self, sem_id: str) -> dict | None:
        if self.count <= 0:
            return None
        parsed = parse_semantic_id(sem_id)
        if not parsed:
            return None
        base_id = parsed["base_id"]
        side = parsed["side"]

        def same_side_index(index: int) -> int:
            if not isinstance(index, int) or index < 0:
                return -1
            if side == "center":
                return index
            x = self.nx[index]
            if side == "L" and x > 0.002:
                return index
            if side == "R" and x < -0.002:
                return index
            return -1

        def finish(candidate: dict | None) -> dict | None:
            if not candidate:
                return None
            index = same_side_index(candidate.get("index", -1))
            if index < 0:
                return None
            return {
                "index": index,
                "confidence": candidate["confidence"],
                "rule": candidate["rule"],
            }

        if base_id == "center":
            return self.infer_center() if side == "center" else None
        if base_id == "upperBody":
            return self.infer_upper_body() if side == "center" else None
        if base_id == "upperBody2":
            return self.infer_upper_body2() if side == "center" else None
        if base_id == "upperBody3":
            return self.infer_upper_body3() if side == "center" else None
        if base_id == "neck":
            return self.infer_neck() if side == "center" else None
        if base_id == "head":
            return self.infer_head() if side == "center" else None
        if base_id == "eye":
            return finish(self.infer_single_eye(side))
        if base_id == "bothEyes":
            return self.infer_both_eyes() if side == "center" else None
        if base_id == "mouth":
            return self.infer_mouth_jaw("mouth") if side == "center" else None
        if base_id == "jaw":
            return self.infer_mouth_jaw("jaw") if side == "center" else None
        if base_id == "arm":
            chain = self.infer_arm_chain(side)
            if chain:
                return finish(
                    {"index": chain["arm"], "confidence": chain["confidence"], "rule": chain["rule"]}
                )
            return None
        if base_id == "elbow":
            chain = self.infer_arm_chain(side)
            if chain and chain["elbow"] >= 0:
                return finish(
                    {
                        "index": chain["elbow"],
                        "confidence": chain["confidence"] * 0.9,
                        "rule": chain["rule"],
                    }
                )
            return None
        if base_id == "wrist":
            chain = self.infer_arm_chain(side)
            if chain and chain["wrist"] >= 0:
                return finish(
                    {
                        "index": chain["wrist"],
                        "confidence": chain["confidence"] * 0.85,
                        "rule": chain["rule"],
                    }
                )
            return None
        if base_id == "leg":
            chain = self.infer_leg_chain(side)
            if chain:
                return finish(
                    {"index": chain["leg"], "confidence": chain["confidence"], "rule": chain["rule"]}
                )
            return None
        if base_id == "knee":
            chain = self.infer_leg_chain(side)
            if chain and chain["knee"] >= 0:
                return finish(
                    {
                        "index": chain["knee"],
                        "confidence": chain["confidence"] * 0.9,
                        "rule": chain["rule"],
                    }
                )
            return None
        if base_id == "ankle":
            chain = self.infer_leg_chain(side)
            if chain and chain["ankle"] >= 0:
                return finish(
                    {
                        "index": chain["ankle"],
                        "confidence": chain["confidence"] * 0.85,
                        "rule": chain["rule"],
                    }
                )
            return None
        if base_id == "toe":
            chain = self.infer_leg_chain(side)
            if chain and chain["toe"] >= 0:
                return finish(
                    {
                        "index": chain["toe"],
                        "confidence": chain["confidence"] * 0.8,
                        "rule": chain["rule"],
                    }
                )
            return None
        if base_id == "lowerBody":
            if side != "center":
                return None
            lb = self.infer_lower_body()
            if lb:
                return finish(lb)
            return None
        return None


def build_structure(model: Any) -> Structure:
    return Structure(model)


def infer_bone_by_structure(structure: Structure, sem_id: str) -> dict | None:
    if not isinstance(structure, Structure):
        structure = Structure(structure)
    return structure.infer_bone_by_structure(sem_id)


# ─────────────────────────────── 名字索引 / 匹配 ───────────────────────────────

class _NameIndex:
    __slots__ = ("exact", "norm", "exact_en", "norm_en")

    def __init__(self) -> None:
        self.exact: dict[str, list[int]] = {}
        self.norm: dict[str, list[int]] = {}
        self.exact_en: dict[str, list[int]] = {}
        self.norm_en: dict[str, list[int]] = {}


def _build_name_index(structure: Structure) -> _NameIndex:
    index = _NameIndex()

    def push(table: dict[str, list[int]], key: str, i: int) -> None:
        if not key:
            return
        index_list = table.get(key)
        if index_list is None:
            table[key] = [i]
        else:
            index_list.append(i)

    for i in range(structure.count):
        name = structure.names[i]
        if name:
            push(index.exact, name, i)
            push(index.norm, normalize_text(name), i)
        name_en = structure.names_en[i]
        if name_en:
            push(index.exact_en, name_en, i)
            push(index.norm_en, normalize_text(name_en), i)
    return index


def _lookup_index(index: _NameIndex, form: Form, use_en: bool) -> list[int]:
    found: dict[int, None] = {}

    def add(table: dict[str, list[int]], key: str) -> None:
        lst = table.get(key)
        if lst:
            for i in lst:
                found[i] = None

    if use_en:
        add(index.exact_en, form.raw)
        add(index.exact_en, form.raw.lower())
        add(index.norm_en, form.norm)
    else:
        add(index.exact, form.raw)
        add(index.norm, form.norm)
    return list(found)


def _score_hit(
    structure: Structure, form: Form, index_hit: list[int], side: str
) -> dict | None:
    best = None
    for index in index_hit:
        bone_name = structure.names[index]
        bone_name_en = structure.names_en[index]
        split = split_bone_side(bone_name)
        if side != "center" and split.side and split.side != side:
            continue
        if side != "center" and not split.side:
            if side == "L" and structure.nx[index] < -0.004:
                continue
            if side == "R" and structure.nx[index] > 0.004:
                continue
        score = 0.0
        via = form.via
        if bone_name == form.raw or bone_name_en == form.raw:
            score = 1.0 if via == "canonical" else 0.95
        elif normalize_text(bone_name) == form.norm:
            score = 0.97 if via == "canonical" else 0.93
        elif normalize_text(bone_name_en) == form.norm:
            score = 0.86
            via = "enfield"
        else:
            score = 0.8
        if is_derived_name(bone_name):
            score -= 0.04
        if best is None or score > best["score"]:
            best = {"index": index, "score": score, "via": via}
    return best


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    s = list(a)
    t = list(b)
    if not s:
        return len(t)
    if not t:
        return len(s)
    prev = list(range(len(t) + 1))
    cur = [0] * (len(t) + 1)
    for i in range(1, len(s) + 1):
        cur[0] = i
        for j in range(1, len(t) + 1):
            cost = 0 if s[i - 1] == t[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev, cur = cur, prev
    return prev[len(t)]


def _fuzzy_match(
    structure: Structure,
    entry: dict,
    side: str,
    claimed: set[int],
) -> dict | None:
    best = None
    aliases: list[str] = []
    for a in (
        [entry["jp"]]
        + list(entry["variants"])
        + list(entry["en"])
        + list(entry["cn"])
        + list(entry["romaji"])
    ):
        core = normalize_text(a)
        if len(core) >= 2:
            aliases.append(core)
    if not aliases:
        return None
    for i in range(structure.count):
        if i in claimed:
            continue
        bone_name = structure.names[i]
        split = split_bone_side(bone_name)
        en_core = normalize_text(structure.names_en[i])
        if side != "center":
            if split.side and split.side != side:
                continue
            if not split.side:
                if side == "L" and structure.nx[i] < -0.004:
                    continue
                if side == "R" and structure.nx[i] > 0.004:
                    continue
        if is_derived_name(bone_name) or is_derived_name(structure.names_en[i]):
            continue
        candidates = [c for c in (split.core, en_core) if c]
        for core in candidates:
            if not core or len(core) < 2:
                continue
            for raw_alias in aliases:
                alias = normalize_text(raw_alias)
                if not alias or is_derived_name(raw_alias):
                    continue
                score = 0.0
                if core == alias:
                    score = 0.99
                elif (
                    len(core) >= len(alias)
                    and alias in core
                    and len(core) / len(alias) <= 1.5
                ):
                    score = 0.72
                elif (
                    len(alias) > len(core)
                    and core in alias
                    and len(alias) / len(core) <= 1.3
                    and len(core) >= 3
                ):
                    score = 0.65
                else:
                    dist = _levenshtein(core, alias)
                    max_len = max(len(core), len(alias))
                    allowed = 2 if max_len >= 7 else 1 if max_len >= 4 else 0
                    if 0 < dist <= allowed:
                        score = 0.6 + (allowed - dist) * 0.05
                if score > (best["score"] if best else 0):
                    best = {
                        "index": i,
                        "score": min(0.78, score),
                        "via": "fuzzy" if core == split.core else "fuzzy-en",
                    }
    return best


# ─────────────────────────────── 解析主流程 ───────────────────────────────

_STRUCTURAL_ORDER = (
    "center", "eye.L", "eye.R", "bothEyes", "head", "neck",
    "upperBody", "upperBody2", "upperBody3", "lowerBody",
    "arm.L", "arm.R", "elbow.L", "elbow.R", "wrist.L", "wrist.R",
    "leg.L", "leg.R", "knee.L", "knee.R", "ankle.L", "ankle.R",
    "toe.L", "toe.R", "mouth", "jaw",
)


def resolve_all(
    model: Any, structural: bool = True, fuzzy: bool = True
) -> dict:
    """解析整个模型 → 语义映射表（与 mmd-standard.js 的 resolveAll 同逻辑）。

    返回 ``{"version", "map", "unresolved", "constraints", "structure", "stats"}``；
    ``map`` 的值是 ``{id, base_id, side, index, name, name_en, confidence, tier, via, rule}``。
    """
    structure = build_structure(model)
    name_index = _build_name_index(structure)
    mapping: dict[str, dict] = {}
    unresolved: list[str] = []
    claimed: set[int] = set()
    by_via: dict[str, int] = {}

    def record(sem_id: str, base_id: str, side: str, entry_meta: dict) -> bool:
        if not entry_meta:
            return False
        idx = entry_meta.get("index", -1)
        if not isinstance(idx, int) or idx < 0 or idx >= structure.count:
            return False
        bone_name = structure.names[idx]
        bone_name_en = structure.names_en[idx]
        confidence = entry_meta.get("score", entry_meta.get("confidence", 0.0))
        confidence = _clamp01(confidence)
        via = entry_meta.get("via") or "structure"
        mapping[sem_id] = {
            "id": sem_id,
            "base_id": base_id,
            "side": side,
            "index": idx,
            "name": bone_name,
            "name_en": bone_name_en,
            "confidence": confidence,
            "tier": confidence_tier(confidence),
            "via": via,
            "rule": entry_meta.get("rule") or "",
        }
        claimed.add(idx)
        by_via[via] = by_via.get(via, 0) + 1
        return True

    # ── 第一轮：名字（精确/归一化/别名/通用名）──
    for sem_id in ALL_SEMANTIC_IDS:
        spec = SEMANTIC_FORMS.get(sem_id)
        if not spec:
            continue
        entry, side, forms = spec.entry, spec.side, spec.forms
        best = None
        for form in forms:
            for hit in _lookup_index(name_index, form, False):
                scored = _score_hit(structure, form, [hit], side)
                if scored and (best is None or scored["score"] > best["score"]):
                    best = scored
        if best is None or best["score"] < 0.9:
            for form in forms:
                for hit in _lookup_index(name_index, form, True):
                    bone_name = structure.names[hit]
                    split = split_bone_side(bone_name)
                    if side != "center" and split.side and split.side != side:
                        continue
                    if side != "center" and not split.side:
                        if side == "L" and structure.nx[hit] < -0.004:
                            continue
                        if side == "R" and structure.nx[hit] > 0.004:
                            continue
                    en_score = 0.86
                    if best is None or en_score > best["score"]:
                        best = {"index": hit, "score": en_score, "via": "enfield"}
        if best and best["score"] >= 0.8:
            record(sem_id, entry["id"], side, best)
        else:
            unresolved.append(sem_id)

    # ── 第二轮：模糊匹配（保守）──
    if fuzzy:
        for sem_id in list(unresolved):
            spec = SEMANTIC_FORMS.get(sem_id)
            if not spec:
                continue
            matched = _fuzzy_match(structure, spec.entry, spec.side, claimed)
            if matched:
                record(sem_id, spec.entry["id"], spec.side, matched)
                unresolved.remove(sem_id)

    # ── 第三轮：无侧别名字 + 几何补侧别 ──
    for sem_id in list(unresolved):
        spec = SEMANTIC_FORMS.get(sem_id)
        if not spec or spec.side == "center":
            continue
        entry, side = spec.entry, spec.side
        cores = set()
        for raw in (
            [entry["jp"]]
            + list(entry["variants"])
            + list(entry["en"])
            + list(entry["cn"])
            + list(entry["romaji"])
        ):
            core = normalize_text(raw)
            if core:
                cores.add(core)
        best_index = -1
        for i in range(structure.count):
            if i in claimed:
                continue
            split = split_bone_side(structure.names[i])
            if split.side:
                continue
            if split.core not in cores:
                continue
            x = structure.nx[i]
            if side == "L" and x <= 0.004:
                continue
            if side == "R" and x >= -0.004:
                continue
            if best_index < 0 or i < best_index:
                best_index = i
        if best_index >= 0:
            record(
                sem_id,
                entry["id"],
                side,
                {"index": best_index, "score": 0.78, "via": "geometry-side"},
            )
            unresolved.remove(sem_id)

    # ── 第四轮：结构回退（少于 8 根骨不做）──
    if structural and structure.count >= 8:
        for sem_id in _STRUCTURAL_ORDER:
            if sem_id in mapping:
                continue
            if sem_id not in unresolved:
                continue
            spec = SEMANTIC_FORMS.get(sem_id)
            if not spec or not spec.entry.get("structural"):
                continue
            inferred = structure.infer_bone_by_structure(sem_id)
            if inferred:
                record(
                    sem_id,
                    spec.entry["id"],
                    spec.side,
                    {
                        "index": inferred["index"],
                        "confidence": inferred["confidence"],
                        "via": "structure",
                        "rule": inferred["rule"],
                    },
                )
                unresolved.remove(sem_id)

    # ── 覆盖率统计 ──
    key_hits = 0
    key_missing: list[str] = []
    for sem_id in KEY_SEMANTICS:
        if sem_id in mapping:
            key_hits += 1
        else:
            key_missing.append(sem_id)
    targets = len(ALL_SEMANTIC_IDS)
    resolved = targets - len(unresolved)
    stats = {
        "targets": targets,
        "resolved": resolved,
        "unresolved": len(unresolved),
        "rate": (resolved / targets) if targets else 0.0,
        "by_via": by_via,
        "key_hits": key_hits,
        "key_total": len(KEY_SEMANTICS),
        "key_rate": key_hits / len(KEY_SEMANTICS),
        "key_missing": key_missing,
        "bones_arranged": len(claimed),
        "low_confidence": sorted(
            [sid for sid, entry in mapping.items() if entry["tier"] == "low"]
        ),
    }
    return {
        "version": MMD_STANDARD_VERSION,
        "map": mapping,
        "unresolved": unresolved,
        "constraints": [],
        "structure": structure,
        "stats": stats,
    }


def get_standard_info(model: Any, resolution: dict | None = None) -> dict:
    """模型尺度信息（modelHeight / modelScale / 关键骨覆盖），与 JS getStandardInfo 对齐。"""
    all_res = resolution if resolution is not None else resolve_all(model)
    structure: Structure = all_res["structure"]
    height = structure.mesh_height
    bone_lengths: list[float] = []
    for i in range(structure.count):
        p = structure.parent[i]
        if p < 0:
            bone_lengths.append(0.0)
            continue
        bone_lengths.append(
            math.dist(
                (structure.px[i], structure.py[i], structure.pz[i]),
                (structure.px[p], structure.py[p], structure.pz[p]),
            )
        )
    key_bones: dict[str, dict | None] = {}
    for sem_id in KEY_SEMANTICS:
        entry = all_res["map"].get(sem_id)
        key_bones[sem_id] = (
            {
                "index": entry["index"],
                "name": entry["name"],
                "confidence": entry["confidence"],
                "tier": entry["tier"],
                "via": entry["via"],
            }
            if entry
            else None
        )
    stats = all_res["stats"]
    return {
        "version": MMD_STANDARD_VERSION,
        "height": height,
        "mesh_height": structure.mesh_height,
        "bone_height": structure.height_bone,
        "model_scale": height / MMD_REFERENCE_HEIGHT,
        "units_per_percent": height / 100.0,
        "unit_height": MMD_REFERENCE_HEIGHT,
        "bone_lengths": bone_lengths,
        "bone_count": structure.count,
        "key_bones": key_bones,
        "coverage": {
            "key_hits": stats["key_hits"],
            "key_total": stats["key_total"],
            "key_rate": stats["key_rate"],
            "key_missing": list(stats["key_missing"]),
            "semantics_resolved": stats["resolved"],
            "semantics_targets": stats["targets"],
            "semantics_rate": stats["rate"],
            "by_via": dict(stats["by_via"]),
        },
    }
