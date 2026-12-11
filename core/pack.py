# -*- coding: utf-8 -*-
"""打包：素材目录 → .lcard（SPEC §5.2 规避布局 + §7.3 写 v2 硬规则 + §1.5 zip 参数）。

打包流程（对应 SPEC §8.4）：

1. 先跑「素材目录模式」校验；有 error 直接拒绝出包（§7.3「必须带 voice」）。
2. 生成 v2 manifest（``contents.lines`` 指向 ``vits/lines.json``，persona 在根）。
3. 把源目录整棵复制进 zip（Live2D 原样保留，不重命名/不扁平化），
   并把根 ``lines.json`` 镜像成 ``vits/lines.json``。
4. 按 §1.5 手工构造 ``ZipInfo`` 写 zip（``manifest.json`` 第一个条目）。
5. 对产物再跑一次 ``.lcard`` 模式校验，两份报告一起返回（§6.6）。

打包阶段自身的失败用 E7xxx 表达，放在返回值的 ``error`` 键里，
**不塞进** ``ValidationIssue``（SPEC §6.6 / §9.2 E7xxx 定位）。
"""

import copy
import os
import tempfile

from . import constants
from . import container
from . import manifest as manifest_mod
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


def collect_plan(src_dir, manifest_bytes):
    """构造打包条目计划。

    :return: ``(plan, mirror_bytes)``；``plan`` 为 ``[(rel, bytes | 路径)]``，
        ``manifest.json`` 永远是第一个条目。
    """
    src_dir = os.path.abspath(src_dir)
    root_lines = os.path.join(src_dir, constants.VOICE_LINES_FILE)
    mirror_rel = constants.VOICE_DIR_DEFAULT + "/" + constants.VOICE_LINES_FILE
    has_root_lines = os.path.isfile(root_lines)

    plan = [("manifest.json", manifest_bytes)]
    mirror_bytes = None
    if has_root_lines:
        with open(root_lines, "rb") as handle:
            mirror_bytes = handle.read()

    for rel_path, full in _iter_files(src_dir):
        if rel_path == constants.MANIFEST_PATH:
            continue  # 清单永远重新生成
        if _is_junk(rel_path):
            continue
        if has_root_lines and rel_path == mirror_rel:
            continue  # 会被根 lines.json 的镜像覆盖
        plan.append((rel_path, full))

    if mirror_bytes is not None:
        plan.append((mirror_rel, mirror_bytes))

    head = plan[:1]
    rest = sorted(plan[1:], key=lambda item: item[0])
    return head + rest, mirror_bytes


def _ascii_violation(plan):
    for rel_path, _payload in plan:
        if not rel_path.isascii():
            return rel_path
    return None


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


# ---------------------------------------------------------------------------
# pack
# ---------------------------------------------------------------------------


def pack(src_dir, out_path, meta=None, progress=None, cancel=None):
    """把素材目录打包成 .lcard。

    :param src_dir: 素材目录（卡根，不要求 manifest.json）。
    :param out_path: 输出 .lcard 路径；缺省扩展名时自动补 ``.lcard``。
    :param meta: 用户填的 ``{"id","name","subtitle","author","view_hint"}``。
    :param progress: ``callback(done_bytes, total_bytes, current_name)``。
    :param cancel: ``callback() -> bool``，返回 True 时中止并清理半成品。
    :return: ``{"ok", "out_path", "bytes", "entries", "report", "source_report",
        "error", "cancelled"?}``。

        * ``report``：产物的 ``.lcard`` 模式校验；源目录校验失败而拒绝出包时，
          这里放的是源目录报告（此时没有产物可校验，让 GUI 仍有内容可展示）。
        * ``source_report``：源目录的 ``dir`` 模式校验。
        * ``error``：打包/写盘阶段失败时的 E7xxx issue（不在 ``issues`` 里）。
    """
    src_dir = os.fspath(src_dir) if src_dir is not None else ""
    out_path = os.fspath(out_path) if out_path is not None else ""

    if not out_path:
        return _failure(_failed_report(), error_code="E7004", path=str(out_path))
    if not out_path.lower().endswith(".lcard"):
        out_path = out_path + ".lcard"

    source_report = validate_mod.validate_path(
        src_dir, mode="dir", meta=meta, require_identity=True
    )

    # -- 输出路径自检（E7004）------------------------------------------------
    if _output_path_problem(src_dir, out_path):
        return _failure(source_report, error_code="E7004", path=out_path)
    parent = os.path.dirname(os.path.abspath(out_path)) or "."
    if not os.path.isdir(parent):
        return _failure(source_report, error_code="E7004", path=out_path)

    # -- 源目录有 error：拒绝出包（§7.3）------------------------------------
    if not source_report.get("ok"):
        result = _failure(source_report)
        result["report"] = copy.deepcopy(source_report)
        result["refused"] = True
        return result

    if _cancelled(cancel):
        return _failure(source_report, cancelled=True)

    # -- 生成 manifest 与条目计划 -------------------------------------------
    try:
        manifest_obj = manifest_mod.build_manifest(src_dir, meta)
        manifest_bytes = manifest_mod.dumps(manifest_obj)
        plan, _mirror = collect_plan(src_dir, manifest_bytes)
    except OSError as exc:
        return _failure(source_report, error_code="E7005", detail=str(exc))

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

        entry_count, _uncompressed = container.write_lcard(temp_path, _entries())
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
    }


def _remove(path):
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass
