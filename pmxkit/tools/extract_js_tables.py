#!/usr/bin/env python3
"""开发期工具：从自研引擎的 mmd-standard.js / mmd-expression.js 提取数据表。

只在**升级语义表**时手工运行；生成物（semantic_data.py / morph_data.py）进仓库，
运行时不依赖 JS 文件、也不调用 Node。生成物是纯 Python 字面量。

用法（引擎目录默认 E:\\自研引擎）::

    python pmxkit/tools/extract_js_tables.py --engine E:\\自研引擎

来源（只读）：
  - src/anim/mmd-standard.js   MMD_BONE_SEMANTICS / KEY_SEMANTICS / DERIVED_WORD_MARKERS
  - src/anim/mmd-expression.js EXPRESSION_DEFS / REQUIRED_EXPRESSIONS / INVERSE_TOKENS

脚本只用标准库，按「JS 单引号字符串 + 数组/对象字面量」的最小语法做提取
（这两张表里没有转义、没有双引号、没有反斜杠，已由单元测试断言提取结果）。
"""

from __future__ import annotations

import argparse
import pprint
import re
import sys
from pathlib import Path

DEFAULT_ENGINE = Path(r"E:\自研引擎")

HEADER = (
    "# 自动生成，请勿手改。\n"
    "# 生成器：pmxkit/tools/extract_js_tables.py\n"
    "# 来源：{source}（只读；运行时不再依赖 JS 文件）\n"
)


def _match_bracket(text: str, open_index: int, opener: str, closer: str) -> int:
    """从 open_index（指向 opener）开始找配对的 closer，跳过单引号字符串。"""
    depth = 0
    i = open_index
    in_string = False
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                in_string = False
        else:
            if ch == "'":
                in_string = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise ValueError(f"括号不配对：offset {open_index}")


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """按顶层分隔符切分（跳过字符串与 () [] {} 内部）。"""
    parts: list[str] = []
    depth = 0
    in_string = False
    start = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                in_string = False
        else:
            if ch == "'":
                in_string = True
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == sep and depth == 0:
                parts.append(text[start:i])
                start = i + 1
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def _strings_in(text: str) -> list[str]:
    """提取一段 JS 里的全部单引号字符串（表里没有转义/单引号嵌套）。"""
    return re.findall(r"'([^']*)'", text)


def _parse_field(text: str, name: str) -> str:
    """取 `name: value` 的 value 文本（value 为字符串 / 数组 / true/false）。"""
    m = re.search(rf"(?:^|[\s{{,]){re.escape(name)}\s*:\s*", text)
    if not m:
        raise ValueError(f"缺少字段 {name}")
    i = m.end()
    if text[i] == "[":
        j = _match_bracket(text, i, "[", "]")
        return text[i : j + 1]
    m2 = re.match(r"'[^']*'|true|false|[0-9.]+", text[i:])
    if not m2:
        raise ValueError(f"字段 {name} 的值无法解析：{text[i:i + 30]!r}")
    return m2.group(0)


def _find_js_block(text: str, start_marker: str, end_marker: str) -> str:
    i = text.index(start_marker) + len(start_marker)
    j = text.index(end_marker, i)
    return text[i:j]


def extract_semantics(js_text: str) -> dict:
    block = _find_js_block(
        js_text,
        "export const MMD_BONE_SEMANTICS = Object.freeze([",
        "/** id → 语义条目 */",
    )
    entries = []
    pos = 0
    while True:
        m = re.search(r"\bsem\s*\(", block[pos:])
        if not m:
            break
        open_index = pos + m.end() - 1
        close_index = _match_bracket(block, open_index, "(", ")")
        args = _split_top_level(block[open_index + 1 : close_index])
        pos = close_index + 1
        if len(args) not in (2, 3):
            raise ValueError(f"sem() 参数个数异常：{args[:2]}")
        sid = _strings_in(args[0])[0]
        jp = _strings_in(args[1])[0]
        opts_text = args[2] if len(args) == 3 else "{}"
        if not (opts_text.startswith("{") and opts_text.endswith("}")):
            raise ValueError(f"sem({sid}) 的 opts 不是对象字面量")
        opts_text = opts_text[1:-1]

        entry = {
            "id": sid,
            "jp": jp,
            "label": jp,
            "side": "center",
            "group": "core",
            "variants": [],
            "en": [],
            "cn": [],
            "romaji": [],
            "structural": False,
            "key": False,
        }
        for field in (
            "label",
            "side",
            "group",
            "variants",
            "en",
            "cn",
            "romaji",
            "structural",
            "key",
        ):
            if not re.search(rf"(?:^|[\s{{,]){field}\s*:", opts_text):
                continue
            raw = _parse_field(opts_text, field)
            if field in ("variants", "en", "cn", "romaji"):
                entry[field] = _strings_in(raw)
            elif field in ("structural", "key"):
                entry[field] = raw.strip() == "true"
            else:
                entry[field] = _strings_in(raw)[0]
        entries.append(entry)

    version = re.search(r"MMD_STANDARD_VERSION\s*=\s*'([^']*)'", js_text).group(1)
    ref_height = float(re.search(r"MMD_REFERENCE_HEIGHT\s*=\s*([0-9.]+)", js_text).group(1))
    key_block = _find_js_block(
        js_text, "export const KEY_SEMANTICS = Object.freeze([", "]);"
    )
    key_semantics = _strings_in(key_block)
    derived_block = _find_js_block(
        js_text, "const DERIVED_WORD_MARKERS = [", "];"
    )
    derived_markers = _strings_in(derived_block)
    return {
        "version": version,
        "reference_height": ref_height,
        "key_semantics": key_semantics,
        "derived_word_markers": derived_markers,
        "semantics": entries,
    }


def _find_top_level_objects(array_text: str) -> list[str]:
    """把数组字面量内部切成顶层对象（大括号配对，跳过字符串）。"""
    objects: list[str] = []
    i = 0
    while i < len(array_text):
        ch = array_text[i]
        if ch == "'":
            j = array_text.index("'", i + 1)
            i = j + 1
            continue
        if ch == "{":
            j = _match_bracket(array_text, i, "{", "}")
            objects.append(array_text[i : j + 1])
            i = j + 1
            continue
        i += 1
    return objects


def extract_expressions(js_text: str) -> dict:
    block = _find_js_block(
        js_text, "const EXPRESSION_DEFS = [", "export const EXPRESSION_GROUPS"
    )
    inner = block[: block.rindex("]")]
    defs = []
    for obj_text in _find_top_level_objects(inner):
        inner_text = obj_text[1:-1]
        entry = {
            "id": _strings_in(_parse_field(inner_text, "id"))[0],
            "label": _strings_in(_parse_field(inner_text, "label"))[0],
            "aliases": {"jp": [], "en": [], "cn": [], "romaji": []},
            "tokens": _strings_in(_parse_field(inner_text, "tokens")),
            "panels": _strings_in(_parse_field(inner_text, "panels")),
            "materialHeuristic": False,
        }
        # aliases 嵌套对象
        alias_m = re.search(r"aliases\s*:\s*\{", inner_text)
        if not alias_m:
            raise ValueError(f"表情组 {entry['id']} 缺少 aliases")
        alias_open = alias_m.end() - 1
        alias_close = _match_bracket(inner_text, alias_open, "{", "}")
        aliases_text = inner_text[alias_open + 1 : alias_close]
        for lang in ("jp", "en", "cn", "romaji"):
            if re.search(rf"(?:^|[\s{{,]){lang}\s*:", aliases_text):
                entry["aliases"][lang] = _strings_in(_parse_field(aliases_text, lang))
        if re.search(r"(?:^|[\s{{,])materialHeuristic\s*:", inner_text):
            entry["materialHeuristic"] = (
                _parse_field(inner_text, "materialHeuristic").strip() == "true"
            )
        defs.append(entry)

    required_block = _find_js_block(
        js_text, "export const REQUIRED_EXPRESSIONS = Object.freeze([", "]);"
    )
    inverse_block = _find_js_block(js_text, "const INVERSE_TOKENS = [", "];")
    return {
        "defs": defs,
        "groups": [d["id"] for d in defs],
        "required": _strings_in(required_block),
        "inverse_tokens": _strings_in(inverse_block),
    }


def _write_python(path: Path, header_source: str, lines: list[str]) -> None:
    header = HEADER.format(source=header_source)
    text = header + "\n" + "\n".join(lines).rstrip() + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path} ({len(text)} chars, LF, UTF-8 no BOM)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine",
        default=str(DEFAULT_ENGINE),
        help="自研引擎根目录（含 src/anim/mmd-standard.js）",
    )
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent.parent),
        help="pmxkit 包目录（默认本脚本的上一级）",
    )
    args = parser.parse_args(argv)
    engine = Path(args.engine)
    out_dir = Path(args.out)
    standard_path = engine / "src" / "anim" / "mmd-standard.js"
    expression_path = engine / "src" / "anim" / "mmd-expression.js"
    for p in (standard_path, expression_path):
        if not p.is_file():
            print(f"找不到来源文件：{p}", file=sys.stderr)
            return 2

    standard_text = standard_path.read_text(encoding="utf-8")
    expression_text = expression_path.read_text(encoding="utf-8")
    semantics = extract_semantics(standard_text)
    expressions = extract_expressions(expression_text)

    # 表完整性自检（避免静默截断）
    if len(semantics["semantics"]) < 60:
        raise SystemExit(f"语义条目只有 {len(semantics['semantics'])} 条，疑似提取失败")
    targets = sum(2 if s["side"] == "both" else 1 for s in semantics["semantics"])
    if targets < 100:
        raise SystemExit(f"语义目标只有 {targets} 条，疑似提取失败")
    if len(expressions["defs"]) != 21:
        raise SystemExit(f"表情组应为 21 个，实际 {len(expressions['defs'])}")

    pp = pprint.PrettyPrinter(width=120, sort_dicts=False, compact=False)
    sem_lines = [
        f"MMD_STANDARD_VERSION = {semantics['version']!r}",
        f"MMD_REFERENCE_HEIGHT = {semantics['reference_height']!r}",
        f"KEY_SEMANTICS = {tuple(semantics['key_semantics'])!r}",
        f"DERIVED_WORD_MARKERS = {tuple(semantics['derived_word_markers'])!r}",
        "",
        "# 每条：id/jp/label/side/group/variants/en/cn/romaji/structural/key",
        f"MMD_BONE_SEMANTICS = {pp.pformat(semantics['semantics'])}",
        "",
        f"BONE_SEMANTIC_COUNT = {len(semantics['semantics'])}",
        f"BONE_TARGET_COUNT = {targets}",
    ]
    _write_python(
        out_dir / "semantic_data.py",
        "mmd-standard.js（v" + semantics["version"] + "）",
        sem_lines,
    )

    expr_lines = [
        f"EXPRESSION_GROUPS = {tuple(expressions['groups'])!r}",
        f"REQUIRED_EXPRESSIONS = {tuple(expressions['required'])!r}",
        f"INVERSE_TOKENS = {tuple(expressions['inverse_tokens'])!r}",
        "",
        "# 每条：id/label/aliases{jp,en,cn,romaji}/tokens/panels/materialHeuristic",
        f"EXPRESSION_DEFS = {pp.pformat(expressions['defs'])}",
    ]
    _write_python(out_dir / "morph_data.py", "mmd-expression.js", expr_lines)
    print(
        f"semantics={len(semantics['semantics'])} targets={targets} "
        f"expressions={len(expressions['defs'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
