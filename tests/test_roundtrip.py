# -*- coding: utf-8 -*-
"""打包 / 解包闭环（SPEC §8.5 的闭环验收）：

``minimal-src`` → ``pack()`` → 产物 ``validate()`` 必须 ok/importable
→ ``unpack()`` → 与源逐文件 SHA-256 一致 → 再校验。
"""

import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _path in (_ROOT, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import _helpers as H  # noqa: E402
from core import api  # noqa: E402

META = {"id": "minimal", "name": "最小测试卡", "view_hint": "bust"}


class PackRoundtripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cardstudio-roundtrip-")
        cls.product = os.path.join(cls.tmp, "minimal-out.lcard")
        cls.progress_calls = []
        cls.result = api.pack(
            str(H.minimal_src()),
            cls.product,
            meta=META,
            progress=lambda done, total, name: cls.progress_calls.append((done, total, name)),
        )
        cls.dest = os.path.join(cls.tmp, "unpacked")
        cls.unpacked = api.unpack(cls.product, cls.dest)

    @classmethod
    def tearDownClass(cls):
        import shutil

        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- pack ---------------------------------------------------------------

    def test_pack_succeeds(self):
        self.assertTrue(self.result["ok"], self.result.get("error"))
        self.assertIsNone(self.result["error"])
        self.assertTrue(os.path.isfile(self.product))
        self.assertEqual(self.result["entries"], 14)
        self.assertGreater(self.result["bytes"], 0)
        self.assertEqual(os.path.getsize(self.product), self.result["bytes"])

    def test_pack_returns_two_reports(self):
        self.assertIn("report", self.result)
        self.assertIn("source_report", self.result)
        self.assertTrue(self.result["source_report"]["ok"])
        self.assertTrue(self.result["report"]["ok"])
        self.assertTrue(self.result["report"]["parsable"])
        self.assertTrue(self.result["report"]["importable"])
        self.assertEqual(H.codes_of_level(self.result["report"], "error"), [])
        self.assertEqual(H.codes_of_level(self.result["report"], "warning"), [])

    def test_product_passes_lcard_validation(self):
        report = api.validate(self.product)
        self.assertTrue(report["ok"])
        self.assertTrue(report["importable"])
        self.assertEqual(H.codes_of_level(report, "error"), [])
        manifest = report["normalized_manifest"]
        self.assertEqual(manifest["contents"]["lines"], "vits/lines.json")
        self.assertEqual(manifest["contents"]["persona"], "persona.txt")
        self.assertEqual(manifest["contents"]["voice"]["dir"], "vits")
        self.assertEqual(manifest["contents"]["voice"]["sampleRate"], 22050)
        self.assertEqual(manifest["contents"]["avatar"]["viewHint"], "bust")

    def test_progress_is_monotonic_and_complete(self):
        self.assertTrue(self.progress_calls, "progress 回调没有被调用")
        totals = {total for _done, total, _name in self.progress_calls}
        self.assertEqual(len(totals), 1, "total_bytes 必须恒定")
        total = totals.pop()
        self.assertGreater(total, 0)
        dones = [done for done, _total, _name in self.progress_calls]
        self.assertEqual(dones, sorted(dones), "done_bytes 必须单调不减")
        self.assertEqual(dones[-1], total, "最后一次回调必须到 100%")
        names = [name for _done, _total, name in self.progress_calls if name]
        self.assertEqual(len(names), 14, "每个条目都应有一次回调")

    # -- unpack -------------------------------------------------------------

    def test_unpack_succeeds(self):
        self.assertTrue(self.unpacked["ok"], self.unpacked.get("error"))
        self.assertEqual(self.unpacked["entries"], 14)
        self.assertEqual(self.unpacked["skipped"], [])
        self.assertEqual(
            os.path.abspath(self.dest), os.path.abspath(self.unpacked["dest_dir"])
        )

    def test_unpacked_files_match_source_hashes(self):
        source = H.minimal_src()
        for dirpath, _dirnames, filenames in os.walk(source):
            for filename in filenames:
                source_file = os.path.join(dirpath, filename)
                rel = os.path.relpath(source_file, source).replace("\\", "/")
                target = os.path.join(self.dest, rel)
                self.assertTrue(os.path.isfile(target), "解包缺少文件：%s" % rel)
                self.assertEqual(
                    H.sha256_file(source_file),
                    H.sha256_file(target),
                    "解包后内容不一致：%s" % rel,
                )

    def test_unpack_creates_runtime_lines_mirror(self):
        root_lines = os.path.join(self.dest, "lines.json")
        mirror = os.path.join(self.dest, "vits", "lines.json")
        self.assertTrue(os.path.isfile(root_lines))
        self.assertTrue(os.path.isfile(mirror))
        self.assertEqual(H.sha256_file(root_lines), H.sha256_file(mirror))

    def test_unpacked_manifest_generated(self):
        import json

        manifest_path = os.path.join(self.dest, "manifest.json")
        self.assertTrue(os.path.isfile(manifest_path))
        with open(manifest_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["format"], "lcard")
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["id"], "minimal")
        self.assertEqual(data["contents"]["lines"], "vits/lines.json")
        self.assertNotIn("checks", data)
        self.assertNotIn("minAppVersion", data)

    def test_unpacked_directory_validates(self):
        report = api.validate(self.dest, mode="dir")
        self.assertTrue(report["ok"], H.codes(report))
        self.assertTrue(report["importable"])

    def test_repack_unpacked_directory(self):
        second = os.path.join(self.tmp, "minimal-out2.lcard")
        result = api.pack(self.dest, second, meta=META)
        self.assertTrue(result["ok"], result.get("error"))
        report = api.validate(second)
        self.assertTrue(report["ok"])
        self.assertTrue(report["importable"])

    def test_repack_has_same_payload_files(self):
        """重打包不变量（SPEC §7.4）：除 manifest 外，文件字节保持一致。"""
        import zipfile

        second = os.path.join(self.tmp, "minimal-out3.lcard")
        result = api.pack(self.dest, second, meta=META)
        self.assertTrue(result["ok"], result.get("error"))

        def payload(path):
            with zipfile.ZipFile(path) as archive:
                return {
                    info.filename: archive.read(info)
                    for info in archive.infolist()
                    if info.filename != "manifest.json"
                }

        self.assertEqual(payload(self.product), payload(second))


class PackFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = H.temp_dir(self)

    def test_pack_refuses_without_voice(self):
        """没有 vits/ 时直接拒绝出包（SPEC §7.3），不产出不可导入的 v2。"""
        source = os.path.join(self.tmp, "no-voice")
        os.makedirs(os.path.join(source, "live2d"))
        os.makedirs(os.path.join(source, "vits"))
        for rel, data in H.base_files().items():
            if rel.startswith("vits/") or rel == "lines.json":
                continue
            target = os.path.join(source, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(data)
        os.rmdir(os.path.join(source, "vits"))
        out = os.path.join(self.tmp, "no-voice.lcard")
        result = api.pack(source, out)
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("refused"))
        self.assertFalse(os.path.exists(out), "拒绝出包时不得留下产物")
        self.assertIn("E3006", H.codes(result["report"]))
        self.assertIn("E3006", H.codes(result["source_report"]))

    def test_pack_rejects_invalid_id(self):
        out = os.path.join(self.tmp, "bad-id.lcard")
        result = api.pack(str(H.minimal_src()), out, meta={"id": "星野爱", "name": "测试"})
        self.assertFalse(result["ok"])
        self.assertIn("E2006", H.codes(result["source_report"]))
        self.assertFalse(os.path.exists(out))

    def test_pack_rejects_reserved_id(self):
        out = os.path.join(self.tmp, "reserved.lcard")
        result = api.pack(str(H.minimal_src()), out, meta={"id": "builtin", "name": "测试"})
        self.assertFalse(result["ok"])
        self.assertIn("E2007", H.codes(result["source_report"]))

    def test_pack_cancel_cleans_up(self):
        out = os.path.join(self.tmp, "cancelled.lcard")
        result = api.pack(str(H.minimal_src()), out, meta=META, cancel=lambda: True)
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("cancelled"))
        self.assertFalse(os.path.exists(out), "取消后不得留下产物")
        leftovers = [name for name in os.listdir(self.tmp) if name.startswith(".cardstudio-")]
        self.assertEqual(leftovers, [], "取消后必须清理临时文件")

    def test_pack_output_inside_source_is_rejected(self):
        out = os.path.join(str(H.minimal_src()), "should-not-write.lcard")
        result = api.pack(str(H.minimal_src()), out, meta=META)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7004")
        self.assertFalse(os.path.exists(out))

    def test_pack_non_ascii_source_name_is_error(self):
        source = os.path.join(self.tmp, "素材目录")
        _copy_tree(str(H.minimal_src()), source)
        with open(os.path.join(source, "中文贴图.png"), "wb") as handle:
            handle.write(b"\x89PNG\r\n")
        out = os.path.join(self.tmp, "nonascii.lcard")
        result = api.pack(source, out, meta={"id": "unit", "name": "测试"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7002")
        self.assertIn("非 ASCII", result["error"]["message"])
        self.assertFalse(os.path.exists(out))

    def test_pack_appends_extension(self):
        out = os.path.join(self.tmp, "noext")
        result = api.pack(str(H.minimal_src()), out, meta=META)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(os.path.isfile(out + ".lcard"))

    def test_pack_missing_source_directory(self):
        missing = os.path.join(self.tmp, "does-not-exist")
        result = api.pack(missing, os.path.join(self.tmp, "x.lcard"))
        self.assertFalse(result["ok"])
        self.assertIn("E1001", H.codes(result["source_report"]))

    def test_pack_4gb_limit_is_e7003(self):
        from unittest import mock

        from core import container

        out = os.path.join(self.tmp, "too-big.lcard")
        with mock.patch.object(container, "zip64_limit", return_value=10):
            result = api.pack(str(H.minimal_src()), out, meta=META)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7003", result["error"])
        self.assertFalse(os.path.exists(out), "超限时不得留下产物")

    def test_pack_write_failure_is_e7001(self):
        from unittest import mock

        from core import container

        out = os.path.join(self.tmp, "write-fail.lcard")
        with mock.patch.object(
            container, "write_lcard", side_effect=container.ContainerWriteError("E7001")
        ):
            result = api.pack(str(H.minimal_src()), out, meta=META)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7001", result["error"])
        self.assertFalse(os.path.exists(out))
        leftovers = [name for name in os.listdir(self.tmp) if name.startswith(".cardstudio-")]
        self.assertEqual(leftovers, [], "写盘失败后必须清理临时文件")

    def test_pack_unexpected_oserror_is_e7005(self):
        from unittest import mock

        from core import pack as pack_mod

        out = os.path.join(self.tmp, "io-fail.lcard")
        with mock.patch.object(pack_mod, "collect_plan", side_effect=OSError("boom")):
            result = api.pack(str(H.minimal_src()), out, meta=META)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "E7005", result["error"])
        self.assertIn("boom", result["error"]["message"])
        self.assertFalse(os.path.exists(out))


def _copy_tree(source, target):
    import shutil

    shutil.copytree(source, target)


if __name__ == "__main__":
    unittest.main()
