# -*- coding: utf-8 -*-
"""容器层自检（SPEC §1.2–§1.5、§4.5、§9.1）：

* 打包产物的条目名必须全正斜杠 / ASCII / 无目录条目 / 无 zip64 / 无注释；
* 读坏 zip 必须用 ``orig_filename`` 才能看到反斜杠；
* 解包必须防 zip 穿越。
"""

import json
import os
import sys
import tempfile
import unittest
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import api, container  # noqa: E402


class PackedContainerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cardstudio-container-")
        cls.lcard = os.path.join(cls.tmp, "packed.lcard")
        cls.result = api.pack(
            str(H.minimal_src()),
            cls.lcard,
            meta={"id": "minimal", "name": "最小测试卡", "view_hint": "bust"},
        )

    @classmethod
    def tearDownClass(cls):
        import shutil

        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pack_succeeded(self):
        self.assertTrue(self.result["ok"], self.result.get("error"))

    def test_all_names_use_forward_slash(self):
        names = H.read_entry_names(self.lcard)
        self.assertTrue(names, "压缩包不能为空")
        for name in names:
            self.assertNotIn("\\", name, "条目名出现反斜杠：%r" % name)
            self.assertFalse(name.startswith("/"), "条目名不能以 / 开头：%r" % name)
            self.assertNotIn("..", name.split("/"), "条目名不能含 ..：%r" % name)
            self.assertTrue(name.isascii(), "条目名必须是 ASCII：%r" % name)
            self.assertFalse(name.endswith("/"), "不得写目录条目：%r" % name)

    def test_no_directory_entries(self):
        with zipfile.ZipFile(self.lcard) as archive:
            for info in archive.infolist():
                self.assertFalse(info.is_dir(), "不得有目录条目：%r" % info.filename)

    def test_no_zip64(self):
        self.assertFalse(container.has_zip64(self.lcard), "本格式禁止 zip64")
        with zipfile.ZipFile(self.lcard) as archive:
            for info in archive.infolist():
                tags = [tag for tag, _data in container._iter_extra_fields(info.extra)]  # noqa: SLF001
                self.assertNotIn(0x0001, tags, "条目带了 zip64 extra field：%r" % info.filename)

    def test_manifest_is_first_entry(self):
        names = H.read_entry_names(self.lcard)
        self.assertEqual(names[0], "manifest.json", "推荐 manifest 第一个条目")

    def test_no_archive_comment(self):
        with zipfile.ZipFile(self.lcard) as archive:
            self.assertEqual(archive.comment, b"")

    def test_no_data_descriptor(self):
        with zipfile.ZipFile(self.lcard) as archive:
            for info in archive.infolist():
                self.assertEqual(
                    info.flag_bits & 0x0008, 0, "已知长度写入不应产生 data descriptor：%r" % info.filename
                )

    def test_compression_methods(self):
        with zipfile.ZipFile(self.lcard) as archive:
            methods = {info.filename: info.compress_type for info in archive.infolist()}
        for name, method in methods.items():
            self.assertIn(method, (0, 8), "只允许 deflate/store：%s=%d" % (name, method))
        self.assertEqual(methods["vits/mel2wav.ms"], 0, ".ms 已压缩，应当用 store 省 CPU")
        self.assertEqual(methods["live2d/textures/texture_00.png"], 0, ".png 应当用 store")
        self.assertEqual(methods["manifest.json"], 8, "JSON 应当用 deflate")

    def test_entry_count(self):
        self.assertEqual(self.result["entries"], 14)


class WriteLcardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_rejects_backslash_name(self):
        out = os.path.join(self.tmp, "x.lcard")
        with self.assertRaises(ValueError):
            container.write_lcard(out, [("a\\b.txt", b"x")])

    def test_rejects_absolute_name(self):
        out = os.path.join(self.tmp, "x.lcard")
        for name in ("/abs.txt", "C:/x.txt"):
            with self.assertRaises(ValueError):
                container.write_lcard(out, [(name, b"x")])

    def test_rejects_dotdot(self):
        out = os.path.join(self.tmp, "x.lcard")
        with self.assertRaises(ValueError):
            container.write_lcard(out, [("../x.txt", b"x")])

    def test_rejects_directory_entry(self):
        out = os.path.join(self.tmp, "x.lcard")
        with self.assertRaises(ValueError):
            container.write_lcard(out, [("dir/", b"")])

    def test_rejects_non_ascii(self):
        out = os.path.join(self.tmp, "x.lcard")
        with self.assertRaises(ValueError):
            container.write_lcard(out, [("中文.txt", b"x")])

    def test_allows_non_ascii_when_requested(self):
        """v3 PMX/glTF/image 卡允许中文条目名（HANDOFF §1）：写 UTF-8 标志位且可读回。"""
        out = os.path.join(self.tmp, "cn.lcard")
        count, total = container.write_lcard(
            out,
            [("manifest.json", b"{}"), ("贴图/中文.png", b"x")],
            allow_non_ascii=True,
        )
        self.assertEqual(count, 2)
        self.assertEqual(total, 3)
        with zipfile.ZipFile(out) as archive:
            info = archive.getinfo("贴图/中文.png")
            self.assertTrue(info.flag_bits & 0x800, "非 ASCII 条目名必须带 UTF-8 标志位（bit 11）")
            self.assertEqual(archive.read("贴图/中文.png"), b"x")

    def test_allow_non_ascii_still_rejects_unsafe_paths(self):
        out = os.path.join(self.tmp, "unsafe.lcard")
        for name in ("../中文.txt", "/中文.txt", "C:/中文.txt", "a\\中文.txt", "dir/", "dir//x"):
            with self.assertRaises(ValueError, msg="必须继续拦截：%r" % name):
                container.write_lcard(out, [(name, b"x")], allow_non_ascii=True)

    def test_write_from_path_streams(self):
        out = os.path.join(self.tmp, "stream.lcard")
        payload = os.path.join(self.tmp, "payload.bin")
        data = os.urandom(4096)
        with open(payload, "wb") as handle:
            handle.write(data)
        count, total = container.write_lcard(
            out, [("manifest.json", b"{}"), ("vits/mel2wav.ms", payload)]
        )
        self.assertEqual(count, 2)
        self.assertEqual(total, len(data) + 2)
        with zipfile.ZipFile(out) as archive:
            self.assertEqual(archive.read("vits/mel2wav.ms"), data)

    def test_missing_parent_directory_raises_e7001(self):
        out = os.path.join(self.tmp, "no-such-dir", "x.lcard")
        with self.assertRaises(container.ContainerWriteError) as context:
            container.write_lcard(out, [("manifest.json", b"{}")])
        self.assertEqual(context.exception.code, "E7001")


class ReadBrokenZipTests(unittest.TestCase):
    def test_backslash_detected_via_orig_filename(self):
        path = str(H.sample("broken", "backslash-name.lcard"))
        names = H.read_entry_names(path)
        self.assertTrue(
            any("\\" in name for name in names),
            "必须用 orig_filename 才能看到反斜杠：%s" % names,
        )
        # zipfile 的 filename 会被归一化 —— 这正是 SPEC §1.3 提醒的陷阱
        with zipfile.ZipFile(path) as archive:
            normalized = [info.filename for info in archive.infolist()]
        self.assertFalse(any("\\" in name for name in normalized))
        report = api.validate(path)
        self.assertIn("E1004", H.codes(report))

    def test_zip_source_skips_unsafe_names(self):
        path = str(H.sample("broken", "traversal.lcard"))
        source = container.ZipSource(path)
        try:
            self.assertFalse(source.has_file("../evil.model3.json"))
            self.assertEqual(source.find_any("../evil.model3.json"), None)
        finally:
            source.close()

    def test_has_zip64_false_on_fixture(self):
        self.assertFalse(container.has_zip64(str(H.sample("minimal.lcard"))))

    def test_inspect_container_counts(self):
        info = container.inspect_container(str(H.sample("minimal.lcard")))
        self.assertEqual(info.error, "")
        self.assertEqual(len(info.file_entries), 14)
        self.assertGreater(info.total_uncompressed, 0)
        self.assertEqual(len(info.entries), 14)

    def test_bad_file_reports_error(self):
        path = os.path.join(H.temp_dir(self), "not-a-zip.lcard")
        with open(path, "wb") as handle:
            handle.write(b"this is not a zip file")
        info = container.inspect_container(path)
        self.assertTrue(info.error)
        self.assertIn("zip", info.error)
        report = api.validate(path)
        self.assertEqual(H.codes_of_level(report, "error"), ["E1001"])
        self.assertFalse(report["parsable"])


class SourceViewTests(unittest.TestCase):
    def test_wrapped_card_prefix_source(self):
        path = str(H.sample("broken", "wrapped-one-level.lcard"))
        source = container.ZipSource(path)
        try:
            location = container.locate_manifest(source.info.entries)
            self.assertEqual(location.kind, "wrapped")
            self.assertEqual(location.prefix, "wrap")
            prefixed = container.PrefixedSource(source, location.prefix)
            self.assertTrue(prefixed.has_file("manifest.json"))
            self.assertTrue(prefixed.has_file("vits/meta.json"))
            self.assertFalse(prefixed.has_file("wrap/vits/meta.json"))
            self.assertTrue(prefixed.read("manifest.json"))
        finally:
            source.close()

    def test_dir_source_is_case_sensitive(self):
        tmp = H.temp_dir(self)
        os.makedirs(os.path.join(tmp, "Textures"))
        with open(os.path.join(tmp, "Textures", "Texture_00.png"), "wb") as handle:
            handle.write(b"png")
        source = container.DirSource(tmp)
        self.assertTrue(source.has_file("Textures/Texture_00.png"))
        self.assertFalse(source.has_file("textures/texture_00.png"))
        self.assertEqual(
            source.find_ci_file("textures/texture_00.png"), "Textures/Texture_00.png"
        )

    def test_dir_source_aliases_mirror(self):
        tmp = H.temp_dir(self)
        os.makedirs(os.path.join(tmp, "vits"))
        with open(os.path.join(tmp, "lines.json"), "wb") as handle:
            handle.write(b'{"lines": []}')
        source = container.DirSource(tmp, aliases={"vits/lines.json": "lines.json"})
        self.assertTrue(source.has_file("vits/lines.json"))
        self.assertEqual(source.read("vits/lines.json"), b'{"lines": []}')

    def test_safe_entry_name(self):
        self.assertTrue(container.is_safe_entry_name("a/b.txt"))
        self.assertTrue(container.is_safe_entry_name("manifest.json"))
        for unsafe in ("../a.txt", "/a.txt", "a\\b.txt", "C:/a.txt", "a//b.txt", "a/./b.txt", "dir/"):
            self.assertFalse(container.is_safe_entry_name(unsafe), unsafe)
        self.assertFalse(container.is_safe_entry_name(""))


class UnpackSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_traversal_card_does_not_escape(self):
        dest = os.path.join(self.tmp, "out")
        result = api.unpack(str(H.sample("broken", "traversal.lcard")), dest)
        self.assertTrue(result["ok"], "可解析的卡应当能解包（不安全条目被跳过）")
        self.assertIn("../evil.model3.json", result["skipped"])
        self.assertFalse(
            os.path.exists(os.path.join(self.tmp, "evil.model3.json")),
            "不得在解包目录之外落盘",
        )
        self.assertEqual(result["entries"], 14)

    def test_wrapped_card_extracts_flat(self):
        dest = os.path.join(self.tmp, "flat")
        result = api.unpack(str(H.sample("broken", "wrapped-one-level.lcard")), dest)
        self.assertTrue(result["ok"])
        self.assertTrue(os.path.isfile(os.path.join(dest, "manifest.json")))
        self.assertFalse(os.path.isdir(os.path.join(dest, "wrap")))

    def test_parsable_false_refuses(self):
        dest = os.path.join(self.tmp, "refused")
        result = api.unpack(str(H.sample("broken", "missing-manifest.lcard")), dest)
        self.assertFalse(result["ok"])
        self.assertEqual(result["entries"], 0)
        self.assertIn("E1002", H.codes(result["report"]))

    def test_missing_input(self):
        dest = os.path.join(self.tmp, "nope")
        result = api.unpack(str(H.sample("no-such.lcard")), dest)
        self.assertFalse(result["ok"])
        self.assertIn("E1001", H.codes(result["report"]))

    def test_unpack_creates_destination(self):
        dest = os.path.join(self.tmp, "a", "b", "c")
        result = api.unpack(str(H.sample("minimal.lcard")), dest)
        self.assertTrue(result["ok"])
        self.assertTrue(os.path.isdir(dest))
        self.assertEqual(result["entries"], 14)


if __name__ == "__main__":
    unittest.main()
