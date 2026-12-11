# -*- coding: utf-8 -*-
"""测试共用夹具（不是 TestCase，`unittest discover` 不会收集本文件）。

约定：所有合成卡都以 ``samples/minimal-src`` 为底稿，保证基线问题只有
``I5001`` / ``I5002`` 两条 info，方便断言「只多出某个码」。
"""

import hashlib
import json
import sys
import warnings
import zipfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _path in (str(_ROOT), str(_HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

SAMPLES = _ROOT / "samples"
MINIMAL_SRC = SAMPLES / "minimal-src"

#: 规范卡（minimal-src 打包后）在 .lcard 模式下必然出现的 info
BASELINE_CODES = {"I5001", "I5002"}


def sample(*parts):
    return SAMPLES.joinpath(*parts)


def minimal_src():
    return MINIMAL_SRC


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def codes(report):
    """report 里出现的码（保持顺序）。"""
    return [item["code"] for item in report.get("issues", [])]


def codes_of_level(report, level):
    return [item["code"] for item in report.get("issues", []) if item["level"] == level]


def default_manifest():
    """一张规范 v2 卡的最小 manifest。"""
    return {
        "format": "lcard",
        "version": 2,
        "id": "unit",
        "name": "单元测试卡",
        "subtitle": "CardStudio 单测",
        "author": "CardStudio",
        "createdAt": "2026-12-11T00:00:00Z",
        "contents": {
            "avatar": {
                "type": "live2d",
                "entry": "live2d/minimal.model3.json",
                "viewHint": "bust",
            },
            "voice": {"dir": "vits", "sampleRate": 22050},
            "persona": "persona.txt",
            "lines": "vits/lines.json",
        },
    }


def base_files():
    """minimal-src 的全部文件 + ``vits/lines.json`` 镜像（规范卡的运行时布局）。"""
    files = {}
    for path in sorted(MINIMAL_SRC.rglob("*")):
        if path.is_file():
            rel = path.relative_to(MINIMAL_SRC).as_posix()
            files[rel] = path.read_bytes()
    files["vits/lines.json"] = files["lines.json"]
    return files


def write_zip(path, entries, comment=b"", method=zipfile.ZIP_DEFLATED):
    """按原样写 zip（不做名称校验），用于构造反例。

    :param entries: ``[(name, bytes)]``，允许重名、允许目录条目、允许绝对路径。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", allowZip64=True) as archive:
        if comment:
            archive.comment = comment
        # 重名条目是 E1006 的测试素材，zipfile 会打 UserWarning，测试输出保持干净
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:.*")
            for name, data in entries:
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = method
                archive.writestr(info, data)
    return path


def make_card(
    path,
    manifest_obj=None,
    files=None,
    remove=(),
    replace=None,
    extra=(),
    comment=b"",
    method=zipfile.ZIP_DEFLATED,
    manifest_first=True,
):
    """用底稿 + 覆盖项合成一张卡。

    :param manifest_obj: manifest dict；``None`` 表示用 :func:`default_manifest`。
    :param files: 完整文件表；``None`` 表示用 :func:`base_files`。
    :param remove: 要删掉的相对路径。
    :param replace: ``{相对路径: bytes}`` 覆盖/新增。
    :param extra: 额外的 ``(name, bytes)`` 原始条目（可重名/目录条目）。
    """
    table = dict(files) if files is not None else base_files()
    for rel in remove:
        table.pop(rel, None)
    if replace:
        table.update(replace)

    manifest_data = json.dumps(
        manifest_obj if manifest_obj is not None else default_manifest(),
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")

    entries = [("manifest.json", manifest_data)] + sorted(table.items())
    if not manifest_first:
        entries = sorted(table.items()) + [("manifest.json", manifest_data)]
    entries = list(entries) + list(extra)
    return write_zip(path, entries, comment=comment, method=method)


def update_manifest(manifest_obj, path, value):
    """按 ``contents.avatar.entry`` 这种点路径更新 manifest（返回同一个对象）。"""
    node = manifest_obj
    keys = path.split(".")
    for key in keys[:-1]:
        node = node.setdefault(key, {})
    node[keys[-1]] = value
    return manifest_obj


def read_entry_names(path):
    """读取压缩包的原始条目名（``ZipInfo.orig_filename``，未归一化）。"""
    with zipfile.ZipFile(path) as archive:
        return [info.orig_filename for info in archive.infolist()]


def make_stub_container(entries):
    """构造只用于规则单测的 ``ContainerInfo``。"""
    from core import container

    return container.ContainerInfo(entries=list(entries))


def make_stub_entry(
    name,
    file_size=10,
    method=8,
    flag_bits=0,
    is_dir=False,
    orig_name=None,
    compress_size=10,
    order=0,
):
    from core import container

    return container.ZipEntryInfo(
        orig_name=orig_name if orig_name is not None else name,
        name=name,
        is_dir=is_dir,
        method=method,
        flag_bits=flag_bits,
        file_size=file_size,
        compress_size=compress_size,
        order=order,
    )


def temp_dir(testcase, prefix="cardstudio-test-"):
    """给 TestCase 注册一个自动清理的临时目录。"""
    import tempfile

    directory = tempfile.mkdtemp(prefix=prefix)
    testcase.addCleanup(_rmtree, directory)
    return directory


def _rmtree(directory):
    import shutil

    shutil.rmtree(directory, ignore_errors=True)


def manifest_from_json_bytes(data):
    return json.loads(data.decode("utf-8-sig"))


def assert_codes(testcase, report, *expected):
    """断言期望的码全部出现。"""
    actual = codes(report)
    for code in expected:
        testcase.assertIn(code, actual, "缺少期望的码 %s；实际为 %s" % (code, actual))


def assert_exact_codes(testcase, report, *expected, allow=()):
    """断言码集合 = 期望 ∪ 允许的基线码。"""
    actual = set(codes(report))
    allowed = set(expected) | set(allow)
    testcase.assertEqual(actual, allowed, "码集合不符：实际 %s，期望 %s" % (sorted(actual), sorted(allowed)))
