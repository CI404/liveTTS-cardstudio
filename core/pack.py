# -*- coding: utf-8 -*-
"""打包：素材目录 → .lcard。

同时支持两种卡形态（PACKER_ALIGN_v3 D1/D4）：

* **v2**（Live2D 卡，现有 GUI 路径）：``manifest.version = 2``，
  ``contents = {avatar(live2d), voice, persona, lines}``；
* **v3**（卡 v3，PACKER_HANDOFF §1/§7/§12.2）：``manifest.version = 3``，
  ``contents = {persona, voice, lines, anim(pmx/gltf/image), live2dHint}``，
  必须带 ``report.json``；PMX 卡片另把 PMX + 引用贴图放到 ``pmx/``，
  pmxkit 可用时写全四个烘焙文件（rig/expressions/materials/idle）。

打包流程：

1. 先生成候选 manifest（按 ``--format`` / 素材内容选 v2/v3）。
2. v3 或 PMX：调用 ``pmxkit.analyze``（可选依赖，不在时写最小 report）→
   写 ``report.json`` 与烘焙文件；PMX 贴图按 PMX 内相对路径规划到 ``pmx/``。
3. 用**最终 manifest + 重排预演（extra_files）**校验源目录；有 error 拒绝出包。
4. 按 §1.5 手工构造 ``ZipInfo`` 写 zip（``manifest.json`` 第一个条目）；
   源目录里 ``live2d/``（v3 不内嵌）与 PMX 原目录（改由 ``pmx/`` 提供）不重复复制。
5. 对产物再跑一次 ``.lcard`` 模式校验，两份报告一起返回（§6.6）。

条目名编码（E7002）：v2 Live2D 卡仍要求全 ASCII（model3.json 按文件名引用资源，
改名会坏）；v3 卡且 ``contents.anim.type`` 为 pmx/gltf/image 时允许中文条目名
（PACKER_HANDOFF §1：PMX 贴图路径写在 PMX 内，按原始引用逐字节放置）。

打包阶段自身的失败用 E7xxx 表达，放在返回值的 ``error`` 键里。
"""

import copy
import os
import tempfile

from . import constants
from . import container
from . import language as language_mod
from . import manifest as manifest_mod
from . import pmxlayout
from . import report as report_mod
from . import validate as validate_mod
from .errors import issue

__all__ = ["pack", "collect_plan"]


class _Cancelled(Exception):
    """内部：取消信号。"""


def _safe_call(callback, *args):
    """回调是 GUI 代码，异常不能把打包流程带崩。"""
    if callback is None:
        return None
    try:
        return callback(*args)
    except Exception:  # noqa: BLE001 - GUI 回调必须隔离
        return None


def _cancelled(cancel):
    return bool(_safe_call(cancel))


def _failed_report():
    return {
        "ok": False,
        "parsable": False,
        "importable": False,
        "issues": [],
        "normalized_manifest": None,
    }


def _failure(source_report, error_code=None, cancelled=False, **fields):
    result = {
        "ok": False,
        "out_path": "",
        "bytes": 0,
        "entries": 0,
        "report": _failed_report(),
        "source_report": source_report,
        "error": issue(error_code, **fields) if error_code else None,
        "report_json": None,
        "manifest_version": None,
    }
    if cancelled:
        result["cancelled"] = True
    return result


# ---------------------------------------------------------------------------
# 源目录扫描与条目计划
# ---------------------------------------------------------------------------


def _is_junk(rel_path):
    base = rel_path.rsplit("/", 1)[-1]
    if base in constants.JUNK_FILE_NAMES:
        return True
    for prefix in constants.JUNK_DIR_PREFIXES:
        if rel_path.startswith(prefix) or ("/" + prefix) in rel_path:
            return True
    return False


def _iter_files(root):
    """遍历素材目录，产出 ``(rel_posix, full_path)``；跳过符号链接。"""
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        dirnames[:] = [
            name for name in dirnames if not os.path.islink(os.path.join(dirpath, name))
        ]
        filenames.sort()
        rel_dir = os.path.relpath(dirpath, root)
        base = "" if rel_dir == "." else rel_dir.replace("\\", "/")
        for filename in filenames:
            full = os.path.join(dirpath, filename)
            if os.path.islink(full):
                continue
            yield (base + "/" + filename).lstrip("/"), full


def _payload_size(payload):
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return len(payload)
    return os.path.getsize(payload)


def _path_key(path):
    """源文件路径比较 key（Windows 大小写不敏感）。"""
    return os.path.normcase(os.path.abspath(path))


def _is_card_keep_file(rel_path):
    """PMX 原目录与卡根重叠时，这些卡文件仍从源目录原样保留。"""
    if rel_path in (constants.PERSONA_FILE, constants.VOICE_LINES_FILE):
        return True
    return rel_path.startswith(constants.VOICE_DIR_DEFAULT + "/")


def collect_plan(
    src_dir,
    manifest_bytes,
    generated=None,
    extra_files=None,
    prune_prefixes=(),
    prune_dir="",
    consumed=None,
):
    """构造打包条目计划。

    :param src_dir: 素材目录（卡根）。
    :param manifest_bytes: 新 manifest.json 的字节。
    :param generated: ``{卡内路径: bytes}`` 打包器生成物（report.json / 烘焙文件）。
    :param extra_files: ``{卡内路径: 磁盘路径}`` PMX 重排进 ``pmx/`` 的条目。
    :param prune_prefixes: 从源目录复制里剔除的目录前缀（v3 不内嵌的 live2d 外观目录）。
    :param prune_dir: PMX 所在磁盘目录；该目录里的文件不按原路径复制
        （只保留 persona / lines / vits 等卡文件，其余由 ``extra_files`` 以 ``pmx/`` 布局提供）。
    :param consumed: 已被 ``extra_files`` 消费的源文件绝对路径 key（见 :func:`_path_key`）。
    :return: ``(plan, mirror_bytes)``；``plan`` 为 ``[(rel, bytes | 路径)]``，
        ``manifest.json`` 永远是第一个条目。
    """
    src_dir = os.path.abspath(src_dir)
    generated = dict(generated or {})
    extra_files = dict(extra_files or {})
    consumed = set(consumed or ())
    prune_prefixes = tuple(prune_prefixes or ())
    prune_dir_abs = os.path.abspath(prune_dir) if prune_dir else ""

    root_lines = os.path.join(src_dir, constants.VOICE_LINES_FILE)
    mirror_rel = constants.VOICE_DIR_DEFAULT + "/" + constants.VOICE_LINES_FILE
    # 只有存在语音目录时才把根 lines.json 镜像成 vits/lines.json
    # （v3 允许无语音目录的纯 3D/语音卡，根 lines.json 不镜像）
    has_root_lines = os.path.isfile(root_lines) and os.path.isdir(
        os.path.join(src_dir, constants.VOICE_DIR_DEFAULT)
    )

    skip_names = {constants.MANIFEST_PATH}
    skip_names.update(generated)
    skip_names.update(extra_files)

    plan = [("manifest.json", manifest_bytes)]
    seen = {"manifest.json"}
    mirror_bytes = None
    if has_root_lines:
        with open(root_lines, "rb") as handle:
            mirror_bytes = handle.read()

    for rel_path, full in _iter_files(src_dir):
        if rel_path in skip_names:
            continue  # 清单 / 生成物 / 重排条目永远由打包器提供
        if _is_junk(rel_path):
            continue
        if has_root_lines and rel_path == mirror_rel:
            continue  # 会被根 lines.json 的镜像覆盖
        abs_full = os.path.abspath(full)
        if _path_key(abs_full) in consumed:
            continue
        if prune_prefixes and any(rel_path.startswith(prefix) for prefix in prune_prefixes):
            continue
        if prune_dir_abs:
            try:
                inside = os.path.commonpath([prune_dir_abs, abs_full]) == prune_dir_abs
            except ValueError:  # 不同盘符
                inside = False
            if inside and not _is_card_keep_file(rel_path):
                continue
        plan.append((rel_path, full))
        seen.add(rel_path)

    for rel_path in sorted(generated):
        if rel_path in seen:
            continue
        plan.append((rel_path, generated[rel_path]))
        seen.add(rel_path)
    for rel_path in sorted(extra_files):
        if rel_path in seen:
            continue
        plan.append((rel_path, extra_files[rel_path]))
        seen.add(rel_path)

    if mirror_bytes is not None and mirror_rel not in seen:
        plan.append((mirror_rel, mirror_bytes))
        seen.add(mirror_rel)

    head = plan[:1]
    rest = sorted(plan[1:], key=lambda item: item[0])
    return head + rest, mirror_bytes


def _ascii_violation(plan):
    """E7002 判定：v2 形态下条目名必须全 ASCII，返回第一个违规条目。"""
    for rel_path, _payload in plan:
        if not rel_path.isascii():
            return rel_path
    return None


def _allows_non_ascii_entries(manifest_obj):
    """v3 卡（``contents.anim.type`` 为 pmx/gltf/image）允许非 ASCII 条目名。

    HANDOFF §1：PMX 贴图路径写在 PMX 文件里（自带编码），中文名完全没问题，
    条目名保持与 PMX 内引用逐字节一致即可。v2 Live2D 卡与其它 v3 形态保持 ASCII。
    """
    if not isinstance(manifest_obj, dict):
        return False
    if manifest_obj.get("version") != constants.WRITE_FORMAT_VERSION:
        return False
    contents = manifest_obj.get("contents")
    anim = contents.get("anim") if isinstance(contents, dict) else None
    if not isinstance(anim, dict):
        return False
    return anim.get("type") in constants.ANIM_TYPES


def _size_violation(plan):
    """E7003：单文件或总解压体积超过 4 GB（本格式不用 zip64）。

    返回超限条目的路径；总体积超限时返回 ``""``。
    """
    total = 0
    for rel_path, payload in plan:
        size = _payload_size(payload)
        if size > container.zip64_limit():
            return rel_path
        total += size
        if total > container.zip64_limit():
            return ""
    return None


def _output_path_problem(src_dir, out_path):
    """E7004 判定：输出路径指向目录 / 落在源目录内 / 与源文件相同。"""
    out_abs = os.path.abspath(out_path)
    src_abs = os.path.abspath(src_dir)
    if os.path.isdir(out_abs):
        return "输出路径是一个目录"
    try:
        common = os.path.commonpath([src_abs, out_abs])
    except ValueError:  # 不同盘符
        return ""
    if common == src_abs:
        return "输出路径落在源素材目录内"
    return ""


def _safe_size(path):
    try:
        return int(os.path.getsize(path))
    except (OSError, TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# 生成物：report.json 与烘焙文件
# ---------------------------------------------------------------------------


def _merge_pmxkit_textures(analysis, pmx_plan, extra_files):
    """把 ``pmxkit.analyze`` 给出的贴图引用/真实磁盘路径并入 pmx/ 重排计划。

    正常情况下 :mod:`core.pmxlayout` 的最小 PMX 头部解析已经覆盖全部贴图表；
    这里用 pmxkit 的 ``texturePaths`` / ``textureResolved`` 兜底（例如头部解析失败、
    或 pmxkit 找到更多引用时），保证卡内贴图与 report 一致。
    """
    if not isinstance(analysis, dict) or extra_files is None:
        return
    paths = analysis.get("texturePaths")
    resolved = analysis.get("textureResolved")
    if not isinstance(paths, list) or not isinstance(resolved, dict):
        return
    consumed = pmx_plan.get("consumed")
    if not isinstance(consumed, set):
        consumed = set()
        pmx_plan["consumed"] = consumed
    for raw in paths:
        if not isinstance(raw, str) or not raw:
            continue
        entry = pmxlayout.card_entry_for_ref(raw)
        if entry is None or entry in extra_files:
            continue
        disk = resolved.get(raw)
        if not isinstance(disk, str) or not disk:
            continue
        try:
            if not os.path.isfile(disk):
                continue
        except OSError:
            continue
        extra_files[entry] = disk
        consumed.add(disk)


def _generate_card_files(manifest_obj, info, extra_files=None):
    """按 manifest 的 anim 生成 report.json / 烘焙文件。

    :return: ``(generated: {卡内路径: bytes}, report_obj | None)``。
        同时把实际写出的烘焙文件路径补进 ``manifest_obj.contents.anim``。
    """
    generated = {}
    report_obj = None
    contents = manifest_obj.get("contents")
    anim = contents.get("anim") if isinstance(contents, dict) else None
    pmx_plan = info.get("pmx_plan") or {}
    version = manifest_obj.get("version")

    if isinstance(anim, dict) and anim.get("type") == "pmx" and pmx_plan.get("found"):
        analysis, analyze_error = report_mod.analyze_pmx(pmx_plan["source"])
        if analysis is not None:
            _merge_pmxkit_textures(analysis, pmx_plan, extra_files)
            bake = report_mod.bake_payloads(analysis)
            for _key, manifest_key, filename in constants.BAKE_FILES:
                if filename in bake:
                    generated[filename] = bake[filename]
                    anim[manifest_key] = filename
        warnings = list(pmx_plan.get("warnings") or [])
        errors = []
        if analysis is None:
            # 没有 pmxkit（或解析失败）：最小 report + errors 注明原因
            errors.extend(pmx_plan.get("errors") or [])
            errors.append(analyze_error or "pmxkit 不可用")
        report_obj = report_mod.build_report(
            analysis,
            source_pmx=pmx_plan.get("source_display") or "",
            size_bytes=_safe_size(pmx_plan.get("source")),
            warnings=warnings,
            errors=errors,
        )
        generated[constants.REPORT_FILE] = report_mod.dump_json(report_obj)
    elif version == constants.WRITE_FORMAT_VERSION:
        # 非 PMX 的 v3 卡也必须带 report.json（§7）；无 pmx 时写最小形状
        report_obj = report_mod.minimal_report(source_pmx="", size_bytes=0)
        generated[constants.REPORT_FILE] = report_mod.dump_json(report_obj)

    return generated, report_obj


# ---------------------------------------------------------------------------
# pack
# ---------------------------------------------------------------------------


def pack(
    src_dir,
    out_path,
    meta=None,
    progress=None,
    cancel=None,
    *,
    fmt=None,
    pmx=None,
    live2d_hint=None,
    language=None,
):
    """把素材目录打包成 .lcard。

    :param src_dir: 素材目录（卡根，不要求 manifest.json）。
    :param out_path: 输出 .lcard 路径；缺省扩展名时自动补 ``.lcard``。
    :param meta: 用户填的 ``{"id","name","subtitle","author","view_hint"}``；
        也可带 ``format`` / ``pmx`` / ``live2d_hint`` / ``anim``（见
        :func:`core.manifest.build_manifest_info`）。
    :param progress: ``callback(done_bytes, total_bytes, current_name)``。
    :param cancel: ``callback() -> bool``，返回 True 时中止并清理半成品。
    :param fmt: ``"auto"`` / ``"2"`` / ``"3"``；缺省取 ``meta["format"]``，再缺省 auto。
    :param pmx: PMX 路径（相对素材目录或绝对路径）；缺省自动扫描素材目录 ``*.pmx``。
    :param live2d_hint: ``contents.live2dHint`` dict（CLI 由 ``--hint-from`` 算出）。
    :param language: 显式声明 v3 的 ``manifest.language``（``ja`` / ``zh`` / ``other``）；
        缺省按 ``vits/meta.json`` 符号表推断。与语音推断冲突时 E8103 会拒绝出卡。
    :return: ``{"ok", "out_path", "bytes", "entries", "report", "source_report",
        "error", "report_json", "manifest_version", "cancelled"?}``。

        * ``report``：产物的 ``.lcard`` 模式校验；源目录校验失败而拒绝出包时，
          这里放的是源目录报告（此时没有产物可校验，让 GUI 仍有内容可展示）。
        * ``source_report``：源目录的 ``dir`` 模式校验（用最终 manifest + pmx 重排预演）。
        * ``error``：打包/写盘阶段失败时的 E7xxx issue（不在 ``issues`` 里）。
        * ``report_json``：写进卡的 report.json（dict）；v2 Live2D 卡没有则为 None。
        * ``manifest_version``：写出的 manifest 版本（2 或 3）。
    """
    src_dir = os.fspath(src_dir) if src_dir is not None else ""
    out_path = os.fspath(out_path) if out_path is not None else ""

    if not out_path:
        return _failure(_failed_report(), error_code="E7004", path=str(out_path))
    if not out_path.lower().endswith(".lcard"):
        out_path = out_path + ".lcard"

    meta = meta if isinstance(meta, dict) else {}
    fmt_value = manifest_mod.resolve_format(fmt if fmt is not None else meta.get("format"))

    # -- 1. 候选 manifest + PMX 布局（校验源目录前就要定稿，避免两份 manifest 不一致）
    try:
        info = manifest_mod.build_manifest_info(
            src_dir,
            meta,
            fmt=fmt_value,
            pmx=pmx,
            live2d_hint=live2d_hint,
            language=language,
        )
    except OSError as exc:
        return _failure(_failed_report(), error_code="E7005", detail=str(exc))
    manifest_obj = info["manifest"]
    pmx_plan = info.get("pmx_plan") or {}
    extra_files = dict(info.get("extra_files") or {})

    # -- 2. report.json / 烘焙文件（v3 必须；PMX 卡顺带写烘焙） -----------------
    generated, report_obj = _generate_card_files(manifest_obj, info, extra_files)
    manifest_bytes = manifest_mod.dumps(manifest_obj)

    # -- 3. 用最终 manifest + 重排预演校验源目录 --------------------------------
    source_report = validate_mod.validate_path(
        src_dir,
        mode="dir",
        meta=meta,
        require_identity=True,
        manifest_obj=manifest_obj,
        extra_files=extra_files or None,
    )

    # -- 3.5 report.json 的 language 段（与产物 validate 的语言判定同源） ----------
    if report_obj is not None and isinstance(source_report.get("language"), dict):
        report_obj["language"] = language_mod.report_language(source_report["language"])
        generated[constants.REPORT_FILE] = report_mod.dump_json(report_obj)

    # -- 4. 输出路径自检（E7004）---------------------------------------------
    if _output_path_problem(src_dir, out_path):
        return _failure(source_report, error_code="E7004", path=out_path)
    parent = os.path.dirname(os.path.abspath(out_path)) or "."
    if not os.path.isdir(parent):
        return _failure(source_report, error_code="E7004", path=out_path)

    # -- 5. 源目录有 error：拒绝出包（§7.3 / E8003 路径一致性） -----------------
    if not source_report.get("ok"):
        result = _failure(source_report)
        result["report"] = copy.deepcopy(source_report)
        result["refused"] = True
        result["report_json"] = report_obj
        result["manifest_version"] = manifest_obj.get("version")
        return result

    if _cancelled(cancel):
        return _failure(source_report, cancelled=True)

    # -- 6. 条目计划（源目录 + 生成物 + pmx 重排） ------------------------------
    try:
        plan, _mirror = collect_plan(
            src_dir,
            manifest_bytes,
            generated=generated,
            extra_files=extra_files,
            prune_prefixes=info.get("prune_prefixes") or (),
            prune_dir=info.get("prune_dir") or "",
            consumed={_path_key(path) for path in (pmx_plan.get("consumed") or ())},
        )
    except OSError as exc:
        return _failure(source_report, error_code="E7005", detail=str(exc))

    allow_non_ascii = _allows_non_ascii_entries(manifest_obj)
    if not allow_non_ascii:
        ascii_bad = _ascii_violation(plan)
        if ascii_bad:
            return _failure(source_report, error_code="E7002", path=ascii_bad, name=ascii_bad)

    too_big = _size_violation(plan)
    if too_big is not None:
        return _failure(source_report, error_code="E7003", path=too_big)

    total_bytes = sum(_payload_size(payload) for _rel, payload in plan)

    temp_fd, temp_path = tempfile.mkstemp(
        prefix=".cardstudio-", suffix=".lcard", dir=parent
    )
    os.close(temp_fd)
    entry_count = 0
    try:
        _safe_call(progress, 0, total_bytes, "")
        state = {"done": 0, "written": 0}

        def _entries():
            for rel_path, payload in plan:
                if _cancelled(cancel):
                    raise _Cancelled()
                yield rel_path, payload
                state["done"] += _payload_size(payload)
                state["written"] += 1
                _safe_call(progress, state["done"], total_bytes, rel_path)

        entry_count, _uncompressed = container.write_lcard(
            temp_path, _entries(), allow_non_ascii=allow_non_ascii
        )
        if _cancelled(cancel):
            raise _Cancelled()
        os.replace(temp_path, out_path)
        temp_path = None
    except _Cancelled:
        _remove(temp_path)
        return _failure(source_report, cancelled=True)
    except container.ContainerWriteError as exc:
        _remove(temp_path)
        if exc.code == "E7002":
            return _failure(source_report, error_code="E7002", path=exc.path or "", name=exc.detail)
        if exc.code == "E7003":
            return _failure(source_report, error_code="E7003", path=out_path)
        if exc.code == "E7004":
            return _failure(source_report, error_code="E7004", path=out_path)
        return _failure(source_report, error_code="E7001", path=out_path)
    except OSError as exc:
        _remove(temp_path)
        return _failure(source_report, error_code="E7005", detail=str(exc))
    finally:
        if temp_path and os.path.exists(temp_path):
            _remove(temp_path)

    try:
        product_report = validate_mod.validate_path(out_path, mode="lcard")
        size = os.path.getsize(out_path)
    except OSError as exc:
        return _failure(source_report, error_code="E7005", detail=str(exc))

    ok = bool(product_report.get("ok")) and bool(source_report.get("ok"))
    return {
        "ok": ok,
        "out_path": os.path.abspath(out_path),
        "bytes": size,
        "entries": entry_count,
        "report": product_report,
        "source_report": source_report,
        "error": None,
        "report_json": report_obj,
        "manifest_version": manifest_obj.get("version"),
    }


def _remove(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass
