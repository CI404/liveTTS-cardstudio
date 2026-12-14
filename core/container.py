# -*- coding: utf-8 -*-
"""zip 容器读写与「卡内容来源」抽象。

对应 SPEC：

* §1.2 zip 根布局
* §1.3 条目名（正斜杠、相对路径、无 `..`、无目录条目；v2 卡 ASCII，
  v3 PMX/glTF/image 卡允许 UTF-8 中文名，见 PACKER_HANDOFF §1）
* §1.4 压缩方式与编码
* §1.5 写入参数（**手工构造 ``ZipInfo``**，见 :func:`write_lcard`）
* §2.0 / §6.0 读取时需要同时面对「.lcard 文件」和「素材目录」两种来源

设计要点：

1. 读 zip 时同时保留 ``ZipInfo.orig_filename``（原始中央目录字节）与
   ``ZipInfo.filename``（Python 归一化后的名字）。SPEC §1.3 明确：Windows 上
   ``filename`` 会把 ``\\`` 换成 ``/``，检测反斜杠只能看 ``orig_filename``。
2. 写 zip 时手工构造 ``ZipInfo``：固定时间戳、0644 权限、明确 ``compress_type``、
   ``allowZip64=False``、不写目录条目、不写归档注释。
3. ``DirSource`` / ``ZipSource`` / ``PrefixedSource`` 提供同一套只读接口，
   validate.py 的规则不关心底层是 zip 还是目录。
"""

import os
import posixpath
import re
import shutil
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import constants

__all__ = [
    "ContainerInfo",
    "ContainerWriteError",
    "ManifestLocation",
    "ZipEntryInfo",
    "CardSource",
    "DirSource",
    "PrefixedSource",
    "ZipSource",
    "inspect_container",
    "locate_manifest",
    "write_lcard",
    "has_zip64",
    "is_safe_entry_name",
    "zip64_limit",
]

#: ZIP64 的单文件/总量限制（zipfile 内部常量，这里显式写出来便于 E7003 判断）
ZIP64_LIMIT = (1 << 31) - 1


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class ZipEntryInfo:
    """一个 zip 条目在原始中央目录里的样子（不做任何归一化）。"""

    orig_name: str
    name: str
    is_dir: bool
    method: int
    flag_bits: int
    file_size: int
    compress_size: int
    order: int


@dataclass
class ContainerInfo:
    """zip 容器的体检结果。"""

    entries: list = field(default_factory=list)
    comment: bytes = b""
    error: str = ""

    @property
    def file_entries(self):
        return [entry for entry in self.entries if not entry.is_dir]

    @property
    def total_uncompressed(self):
        return sum(entry.file_size for entry in self.file_entries)


@dataclass(frozen=True)
class ManifestLocation:
    """manifest.json 在压缩包里的位置。

    ``kind``：

    * ``root``    —— 正好在根目录（契约要求）
    * ``wrapped`` —— 唯一一层包装目录里（App 能容忍，W1006）
    * ``deep``    —— 两层及以上，或无法唯一确定根目录（E1003）
    * ``missing`` —— 任何位置都没有（E1002）
    """

    kind: str
    prefix: str = ""
    rel_path: str = constants.MANIFEST_PATH
    depth: int = 0


class ContainerWriteError(Exception):
    """写 .lcard 时的可预期失败（带 SPEC 码，由 pack() 转成 issue）。"""

    def __init__(self, code, detail="", path=""):
        super().__init__("%s: %s" % (code, detail))
        self.code = code
        self.detail = detail
        self.path = path


# ---------------------------------------------------------------------------
# 条目名工具
# ---------------------------------------------------------------------------


def zip64_limit():
    """返回 zip64 触发阈值（4 GB 量级）。"""
    return ZIP64_LIMIT


def _iter_extra_fields(extra):
    """遍历 zip 条目的 extra field，产出 ``(tag, data)``。"""
    offset = 0
    length = len(extra)
    while offset + 4 <= length:
        tag, size = struct.unpack_from("<HH", extra, offset)
        offset += 4
        data = extra[offset:offset + size]
        offset += size
        yield tag, data


def has_zip64(path):
    """检测一个 zip 是否用了 zip64（EOCD64 / locator / 条目 extra 0x0001）。"""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return False
    if b"PK\x06\x06" in raw or b"PK\x06\x07" in raw:
        return True
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                for tag, _data in _iter_extra_fields(info.extra):
                    if tag == 0x0001:
                        return True
    except (OSError, zipfile.BadZipFile):
        return False
    return False


def is_safe_entry_name(name):
    """条目名是否是安全的相对路径（用于解包落盘，SPEC §1.3）。"""
    if not name:
        return False
    if "\\" in name:
        return False
    if name.startswith("/") or name.startswith("//"):
        return False
    if re.match(constants.DRIVE_PREFIX_PATTERN, name):
        return False
    for part in name.split("/"):
        if part in ("", ".", ".."):
            return False
    return True


def _normalized_name(orig_name):
    """把原始条目名归一化成 posix 形式（只替换分隔符，不处理 `..`）。"""
    return orig_name.replace("\\", "/")


def _make_zipinfo(rel_path):
    """按 SPEC §1.5 手工构造一个 ``ZipInfo``。"""
    info = zipfile.ZipInfo(rel_path, date_time=constants.ZIP_FIXED_DATE_TIME)
    info.compress_type = (
        zipfile.ZIP_STORED
        if rel_path.lower().endswith(constants.ZIP_STORE_EXTENSIONS)
        else zipfile.ZIP_DEFLATED
    )
    info.external_attr = constants.ZIP_FILE_MODE << 16
    return info


def _check_writable_name(rel_path, allow_non_ascii=False):
    """写入前自检条目名（违反属于编程错误，直接 ValueError）。

    :param allow_non_ascii: ``True`` 时允许 UTF-8 条目名（v3 PMX/glTF/image 卡，
        HANDOFF §1「允许中文名」）；默认 ``False`` 保持 v2 Live2D 卡的 ASCII 约束。
        反斜杠 / 绝对路径 / 盘符 / ``..`` / 空段 / 目录条目在任何模式下都拒绝。
    """
    if not isinstance(rel_path, str) or not rel_path:
        raise ValueError("条目名必须是非空字符串")
    if "\\" in rel_path:
        raise ValueError("条目名必须用正斜杠：%r" % (rel_path,))
    if rel_path.startswith("/") or rel_path.startswith("//"):
        raise ValueError("条目名必须是相对路径：%r" % (rel_path,))
    if re.match(constants.DRIVE_PREFIX_PATTERN, rel_path):
        raise ValueError("条目名不得带盘符：%r" % (rel_path,))
    if ".." in rel_path.split("/"):
        raise ValueError("条目名不得含 ..：%r" % (rel_path,))
    if "" in rel_path.split("/"):
        raise ValueError("条目名不得含空路径段：%r" % (rel_path,))
    if rel_path.endswith("/"):
        raise ValueError("本契约不写目录条目：%r" % (rel_path,))
    if not allow_non_ascii and not rel_path.isascii():
        raise ValueError("条目名必须是 ASCII：%r" % (rel_path,))


# ---------------------------------------------------------------------------
# 写 .lcard
# ---------------------------------------------------------------------------


def write_lcard(out_path, entries, *, allow_non_ascii=False):
    """把 ``entries`` 写成 .lcard。

    :param out_path: 输出文件路径（父目录必须已存在）。
    :param entries: 可迭代的 ``(rel_path, bytes | os.PathLike)``；
        传路径时按已知大小流式写入，避免整卡进内存。
    :param allow_non_ascii: 允许 UTF-8 条目名（v3 PMX/glTF/image 卡）；默认 ``False``
        仍强制 ASCII（v2 Live2D 卡）。非 ASCII 名由 zipfile 自动写 UTF-8 标志位。
    :return: ``(写入的文件数, 解压后总字节数)``。
    :raises ContainerWriteError: 可预期的写入失败（E7001 / E7003 / E7005）。
    :raises ValueError: 条目名违反 SPEC（编程错误）。
    """
    out_path = str(out_path)
    parent = os.path.dirname(os.path.abspath(out_path))
    if not os.path.isdir(parent):
        raise ContainerWriteError("E7001", detail="目标目录不存在：%s" % parent)

    count = 0
    total = 0
    try:
        with zipfile.ZipFile(
            out_path,
            "w",
            allowZip64=constants.ZIP_ALLOW_ZIP64,
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=constants.ZIP_COMPRESS_LEVEL,
        ) as archive:
            for rel_path, payload in entries:
                _check_writable_name(rel_path, allow_non_ascii=allow_non_ascii)
                info = _make_zipinfo(rel_path)
                if isinstance(payload, (bytes, bytearray, memoryview)):
                    data = bytes(payload)
                    info.file_size = len(data)
                    archive.writestr(info, data)
                    total += len(data)
                else:
                    source = Path(payload)
                    try:
                        size = source.stat().st_size
                    except OSError as exc:
                        raise ContainerWriteError(
                            "E7005", detail="读取源文件失败：%s（%s）" % (source, exc), path=rel_path
                        )
                    info.file_size = size
                    with open(source, "rb") as src, archive.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                    total += size
                count += 1
    except zipfile.LargeZipFile:
        _silent_remove(out_path)
        raise ContainerWriteError(
            "E7003",
            detail="体积超过 4 GB，需拆分素材（本格式禁止 zip64）",
            path=out_path,
        )
    except ContainerWriteError:
        _silent_remove(out_path)
        raise
    except OSError as exc:
        _silent_remove(out_path)
        raise ContainerWriteError(
            "E7001", detail="%s（%s）" % (exc, out_path), path=out_path
        )
    except RuntimeError as exc:  # zipfile 在超出限制时的兜底
        _silent_remove(out_path)
        raise ContainerWriteError("E7003", detail=str(exc), path=out_path)
    return count, total


def _silent_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 读 zip / 定位 manifest
# ---------------------------------------------------------------------------


def locate_manifest(entries):
    """在条目列表里定位 manifest.json（SPEC §6.4 step 2）。"""
    names = [entry.name for entry in entries if not entry.is_dir]
    candidates = [
        entry.name
        for entry in entries
        if not entry.is_dir and entry.name.rsplit("/", 1)[-1] == constants.MANIFEST_PATH
    ]
    if not candidates:
        return ManifestLocation(kind="missing")

    for name in candidates:
        if name == constants.MANIFEST_PATH:
            return ManifestLocation(kind="root", prefix="", rel_path=name, depth=0)

    # 取层数最浅的那个（排序保证结果稳定）
    candidate = sorted(candidates, key=lambda item: (item.count("/"), item))[0]
    prefix = candidate.rsplit("/", 1)[0]
    depth = prefix.count("/") + 1

    # App 只容忍「根下唯一一层包装目录」：所有条目都在这个前缀下
    head = prefix + "/"
    all_names = [entry.name for entry in entries]
    top_level = {name.split("/", 1)[0] for name in all_names}
    wrapped = (
        depth == 1
        and all_names
        and all(name.startswith(head) for name in all_names)
        and top_level == {prefix}
    )
    return ManifestLocation(
        kind="wrapped" if wrapped else "deep",
        prefix=prefix,
        rel_path=candidate,
        depth=depth,
    )


@dataclass
class _SourceIndex:
    files: dict = field(default_factory=dict)
    dirs: set = field(default_factory=set)
    ci_files: dict = field(default_factory=dict)
    ci_dirs: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 卡内容来源（zip / 目录）
# ---------------------------------------------------------------------------


class CardSource:
    """只读的卡内容视图：路径一律是相对卡根目录的 posix 路径。"""

    kind = "base"

    def __init__(self):
        self._files = {}
        self._dirs = set()
        self._ci_files = {}
        self._ci_dirs = {}

    # -- 索引 ---------------------------------------------------------------

    def _rebuild_ci(self):
        self._ci_files = {}
        self._ci_dirs = {}
        for name in self._files:
            self._ci_files.setdefault(name.lower(), []).append(name)
            parent = posixpath.dirname(name)
            while parent:
                self._dirs.add(parent)
                parent = posixpath.dirname(parent)
        for name in sorted(self._dirs):
            self._ci_dirs.setdefault(name.lower(), []).append(name)

    # -- 查询 ---------------------------------------------------------------

    def files(self):
        return list(self._files)

    def directories(self):
        return sorted(self._dirs)

    def total_bytes(self):
        return sum(self._files.values())

    def has_file(self, rel_path):
        return rel_path in self._files

    def has_dir(self, rel_path):
        return rel_path in self._dirs

    def has_any(self, rel_path):
        return rel_path in self._files or rel_path in self._dirs

    def size(self, rel_path):
        return self._files.get(rel_path, 0)

    def find_ci_file(self, rel_path):
        """找「仅大小写不同」的文件条目，返回实际名字或 ``None``。"""
        if not isinstance(rel_path, str):
            return None
        for name in self._ci_files.get(rel_path.lower(), ()):
            if name != rel_path:
                return name
        return None

    def find_ci_dir(self, rel_path):
        if not isinstance(rel_path, str):
            return None
        for name in self._ci_dirs.get(rel_path.lower(), ()):
            if name != rel_path:
                return name
        return None

    def find_ci_any(self, rel_path):
        return self.find_ci_file(rel_path) or self.find_ci_dir(rel_path)

    def find_any(self, rel_path):
        """精确命中优先，否则返回仅大小写不同的条目（用于「存在性」判断）。"""
        if self.has_any(rel_path):
            return rel_path
        return self.find_ci_any(rel_path)

    def read(self, rel_path):  # pragma: no cover - 抽象
        raise NotImplementedError

    def read_head(self, rel_path, limit=262144):  # pragma: no cover - 抽象
        """只读文件头 ``limit`` 字节（贴图尺寸探测用，避免把整张大图读进内存）。"""
        raise NotImplementedError


class DirSource(CardSource):
    """素材目录来源。

    :param root: 素材目录（视为卡根，不要求 manifest.json）
    :param aliases: 虚拟条目映射（``虚拟路径 -> 真实路径``），用于打包时
        「根 lines.json 会自动镜像成 vits/lines.json」的预演。
    :param extra_files: 额外条目映射（``卡内虚拟路径 -> 磁盘真实路径``），用于
        打包前预演「PMX + 贴图会被放进包内 pmx/ 目录」这类重排（路径允许在源目录外）。
    """

    kind = "dir"

    def __init__(self, root, aliases=None, extra_files=None):
        super().__init__()
        self.root = Path(root)
        self.error = ""
        self._real = {}
        self._extra = set()
        if not self.root.is_dir():
            self.error = "素材目录不存在：%s" % self.root
            self._rebuild_ci()
            return

        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames.sort()
            filenames.sort()
            # 不跟随符号链接目录
            dirnames[:] = [name for name in dirnames if not (Path(dirpath) / name).is_symlink()]
            rel_dir = os.path.relpath(dirpath, self.root)
            base = "" if rel_dir == "." else Path(rel_dir).as_posix()
            for filename in filenames:
                path = Path(dirpath) / filename
                if path.is_symlink():
                    continue
                rel_path = (base + "/" + filename).lstrip("/")
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                self._files[rel_path] = size
                self._real[rel_path] = path

        for virtual, real in (aliases or {}).items():
            if virtual in self._files or real not in self._files:
                continue
            self._files[virtual] = self._files[real]
            self._real[virtual] = self._real[real]

        for virtual, real in (extra_files or {}).items():
            if not isinstance(virtual, str) or virtual in self._files:
                continue
            if not is_safe_entry_name(virtual):
                continue
            try:
                path = Path(real)
                if not path.is_absolute():
                    path = self.root / path
                size = path.stat().st_size
                if not path.is_file():
                    continue
            except OSError:
                continue
            self._files[virtual] = size
            self._real[virtual] = path
            self._extra.add(virtual)

        self._rebuild_ci()

    def read(self, rel_path):
        target = self._real.get(rel_path)
        if target is None:
            return None
        try:
            resolved = target.resolve()
            root = self.root.resolve()
            if rel_path not in self._extra and resolved != root and root not in resolved.parents:
                return None
            return resolved.read_bytes()
        except OSError:
            return None

    def read_head(self, rel_path, limit=262144):
        target = self._real.get(rel_path)
        if target is None:
            return b""
        try:
            resolved = target.resolve()
            root = self.root.resolve()
            if rel_path not in self._extra and resolved != root and root not in resolved.parents:
                return b""
            with open(resolved, "rb") as handle:
                return handle.read(limit)
        except OSError:
            return b""


class ZipSource(CardSource):
    """``.lcard`` 来源：打开 zip、索引条目，并保留容器元信息。"""

    kind = "zip"

    def __init__(self, path):
        super().__init__()
        self.path = str(path)
        self.info = ContainerInfo()
        self._archive = None
        self._zipinfo = {}
        self._open()

    # -- 打开与索引 ---------------------------------------------------------

    def _open(self):
        try:
            self._archive = zipfile.ZipFile(self.path, "r")
        except FileNotFoundError:
            self.info.error = "文件不存在：%s" % self.path
            return
        except IsADirectoryError:
            self.info.error = "路径是目录，不是 .lcard：%s" % self.path
            return
        except PermissionError:
            self.info.error = "没有读取权限：%s" % self.path
            return
        except zipfile.BadZipFile as exc:
            self.info.error = "不是 zip 或压缩包已损坏（%s）" % exc
            return
        except (OSError, ValueError) as exc:
            self.info.error = "读取失败：%s" % exc
            return

        try:
            infos = self._archive.infolist()
            self.info.comment = self._archive.comment or b""
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            self.info.error = "读取中央目录失败：%s" % exc
            return

        for order, info in enumerate(infos):
            orig_name = info.orig_filename
            name = _normalized_name(info.filename or orig_name)
            is_dir = bool(info.is_dir()) or orig_name.endswith("/")
            entry = ZipEntryInfo(
                orig_name=orig_name,
                name=name,
                is_dir=is_dir,
                method=info.compress_type,
                flag_bits=info.flag_bits,
                file_size=info.file_size,
                compress_size=info.compress_size,
                order=order,
            )
            self.info.entries.append(entry)
            if is_dir:
                continue
            if not is_safe_entry_name(name):
                # 不安全路径（绝对路径 / `..`）只进容器体检（E1007/E1008），
                # 不进内容索引 —— 否则清单里写 `../x` 会被误判成「文件存在」。
                continue
            # 重名条目：保留第一个（E1006 会报）
            self._zipinfo.setdefault(name, info)
            self._files.setdefault(name, info.file_size)

        self._rebuild_ci()

    # -- 读取 ---------------------------------------------------------------

    def read(self, rel_path):
        info = self._zipinfo.get(rel_path)
        if info is None or self._archive is None:
            return None
        try:
            return self._archive.read(info)
        except Exception:  # 坏条目/加密/CRC 错：交给 E1009/E2001 等规则报告
            return None

    def read_head(self, rel_path, limit=262144):
        info = self._zipinfo.get(rel_path)
        if info is None or self._archive is None:
            return b""
        try:
            with self._archive.open(info) as handle:
                return handle.read(limit)
        except Exception:  # 坏条目/加密：按「读不到」处理
            return b""

    def close(self):
        if self._archive is not None:
            try:
                self._archive.close()
            except OSError:
                pass
            self._archive = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class PrefixedSource(CardSource):
    """把另一个来源「下沉一层」：用于 manifest 位于唯一包装目录的卡。"""

    kind = "zip"

    def __init__(self, base, prefix):
        super().__init__()
        self.base = base
        self.prefix = prefix.strip("/")
        if not self.prefix:
            raise ValueError("PrefixedSource 需要非空前缀")
        head = self.prefix + "/"
        for name, size in base._files.items():
            if name.startswith(head):
                self._files[name[len(head):]] = size
        for name in base._dirs:
            if name == self.prefix or name.startswith(head):
                self._dirs.add(name[len(head):] if name != self.prefix else "")
        self._dirs.discard("")
        self._rebuild_ci()

    def read(self, rel_path):
        return self.base.read(self.prefix + "/" + rel_path)

    def read_head(self, rel_path, limit=262144):
        return self.base.read_head(self.prefix + "/" + rel_path, limit)


def inspect_container(path):
    """打开一个 .lcard 并返回 :class:`ContainerInfo`（不跑校验规则）。"""
    source = ZipSource(path)
    try:
        return source.info
    finally:
        source.close()
