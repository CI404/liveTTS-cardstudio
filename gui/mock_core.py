"""真实核心引擎的假实现（MOCK），用于 core/ 尚未落地时独立开发、演示与冒烟。

原则：**签名与契约逐字一致**，行为故意简单可预期 —— 校验结果写死，但打包仍
写入真实的 zip、进度/取消都真实回调，这样 GUI 的线程、进度条、取消按钮、
出包后重新校验等代码路径都能被跑到，不会被"假成功"掩盖。

契约（与 core-engine 对齐，不要改）::

    api.validate(path, *, mode='auto', target_dir=None, meta=None,
                 fmt=None, pmx=None, live2d_hint=None) -> dict
        {"ok","parsable","importable","issues","normalized_manifest"}
    api.pack(src_dir, out_path, *, meta=None, progress=None, cancel=None,
             fmt=None, pmx=None, live2d_hint=None) -> dict
        progress(done_bytes, total_bytes, current_name); cancel() -> bool
        {"ok","out_path","bytes","entries","report","report_json","manifest_version"}
    api.hint_from_live2d(model_dir) -> dict
        {"ok","hint","error","error_kind"}（live2dkit 可用时转调它）
    api.unpack(lcard_path, dest_dir) -> dict
    api.inspect(lcard_path) -> dict   # report + entries/uncompressed_bytes/manifest/top_level

卡 v3（``fmt="3"`` / 有 pmx 且 auto）：manifest.version=3、不写 avatar、可带
``contents.anim`` / ``contents.live2dHint``、必须带 ``report.json`` —— MOCK 只写
最小形状，够 GUI 结果页展示「模型概况」和冒烟断言 ``manifest_version == 3``。

演示情景（环境变量 CARDSTUDIO_MOCK_SCENARIO 或 set_scenario()）：
* ``demo`` （默认）：素材目录校验得到 1 个 error（E3006 无语音）+ 2 个 warning
  + 1 个 info，``parsable=True, ok=False, importable=False``，用来演示
  "错误时禁用打包 / warning 不渲染成红色 / 长 hint 折叠"。
* ``clean``：0 error、1 warning、1 info，``ok=True, importable=True``，用来
  演示打包全流程（进度、取消、完成后自动复校、成功对话框）。
"""

from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path

IS_MOCK = True
MOCK_NOTE = "MOCK 示例数据（core/ 尚未就绪）"

_SCENARIO = os.environ.get("CARDSTUDIO_MOCK_SCENARIO", "demo").strip().lower()
if _SCENARIO not in ("demo", "clean"):
    _SCENARIO = "demo"


def set_scenario(name: str) -> None:
    """切换演示情景（GUI 的 --scenario 参数用）。"""
    global _SCENARIO
    name = (name or "").strip().lower()
    if name in ("demo", "clean"):
        _SCENARIO = name


def get_scenario() -> str:
    return _SCENARIO


# --------------------------------------------------------------------------
# 固定的 issue 文案。中文、长 hint、空 hint 都要覆盖到，界面才能测出差异。
# --------------------------------------------------------------------------

_E3006 = {
    "code": "E3006",
    "level": "error",
    "path": "vits/",
    "message": (
        "这张卡没有自带语音模型（v2 起语音是必需项）。"
        "manifest.contents.voice.dir 必须指向含 text2dur.ms / mel2wav.ms / meta.json 的目录。"
    ),
    "hint": (
        "准备一份已转换好的 MS Lite 语音模型，放在素材目录的 vits/ 下：\n"
        "1) vits/meta.json —— 记录 sample_rate、symbols、model_text2dur、model_mel2wav；\n"
        "2) vits/text2dur.ms 与 vits/mel2wav.ms —— 由 .pth 转换链路生成，CardStudio 不负责转换；\n"
        "3) vits/tts/accent_dict.json、vits/tts/kana_phoneme.json —— 建议一起复制，缺了只是发音质量下降；\n"
        "4) 重新选择素材文件夹，等「错误 0」后再点「开始打包」。"
    ),
}

_W3007 = {
    "code": "W3007",
    "level": "warning",
    "path": "vits/tts/accent_dict.json",
    "message": "语音 G2P 数据缺失：vits/tts/accent_dict.json（发音质量会下降，但不会报错）",
    "hint": "从模型目录把 tts/ 整个子目录一起复制进 vits/；缺失只会静默降级发音质量。",
}

_W3005 = {
    "code": "W3005",
    "level": "warning",
    "path": "vits/lines.json",
    "message": "两份台词库内容不一致：根 lines.json 与 vits/lines.json",
    "hint": "打包器会以根 lines.json 为准复制到 vits/lines.json；若你手工改过 vits/lines.json，请删掉它让打包器重新生成。",
}

_I5001 = {
    "code": "I5001",
    "level": "info",
    "path": "vits/text2dur.ms",
    "message": "语音模型只校验存在性/大小，未校验是否为有效 MS Lite 模型",
    "hint": "",  # 演示：没有 hint 的条目不应出现「展开建议」
}

_I2003 = {
    "code": "I2003",
    "level": "info",
    "path": "manifest.json",
    "message": "检测到 v1 卡，已按 v2 规则归一化（重打包将升级为 v2）",
    "hint": "用「打包」页重新打包即可输出 v2 清单。",
}

_I5002 = {
    "code": "I5002",
    "level": "info",
    "path": "vits/meta.json",
    "message": "22050 是当前唯一真机实测的采样率",
    "hint": "",
}

_W3003 = {
    "code": "W3003",
    "level": "warning",
    "path": "contents.lines",
    "message": "台词库声明为 lines.json，运行时只读 vits/lines.json，台词可能不生效",
    "hint": "重新打包会自动把台词库镜像到 vits/lines.json，并让清单指向那一份。",
}

_I8001 = {
    "code": "I8001",
    "level": "info",
    "path": "manifest.json",
    "message": "v3 卡没有 live2dHint（纯语音 / 3D 卡，App 不会提示绑定 Live2D）",
    "hint": "",
}


def _issue(template: dict, **overrides) -> dict:
    item = dict(template)
    item.update(overrides)
    return item


def _manifest(
    *,
    voice: bool,
    version: int = 2,
    card_id: str = "minimal",
    card_name: str = "最小测试卡",
    hint: dict | None = None,
    anim: dict | None = None,
) -> dict:
    contents: dict = {
        "persona": "persona.txt",
        "lines": "vits/lines.json",
    }
    if version >= 3:
        if anim:
            contents["anim"] = dict(anim)
        if isinstance(hint, dict) and hint:
            contents["live2dHint"] = {
                key: value
                for key, value in hint.items()
                if key
                in (
                    "names",
                    "motionGroups",
                    "paramSig",
                    "textureCount",
                    "preferredModelId",
                    "params",
                    "paramSource",
                )
            }
    else:
        contents["avatar"] = {
            "type": "live2d",
            "entry": "live2d/minimal.model3.json",
            "viewHint": "auto",
        }
    if voice:
        contents["voice"] = {"dir": "vits", "sampleRate": 22050}
    return {
        "format": "lcard",
        "version": version,
        "id": card_id,
        "name": card_name,
        "subtitle": "CardStudio 夹具",
        "author": "CardStudio",
        "contents": contents,
    }


def _report(*, ok: bool, parsable: bool, importable: bool, issues: list, manifest) -> dict:
    return {
        "ok": ok,
        "parsable": parsable,
        "importable": importable,
        "issues": issues,
        "normalized_manifest": manifest,
    }


def _dir_report(
    *,
    meta: dict | None = None,
    fmt: str | None = None,
    pmx: str | None = None,
    live2d_hint: dict | None = None,
) -> dict:
    meta = meta if isinstance(meta, dict) else {}
    fmt_text = str(fmt or "").strip().lower()
    if fmt_text.startswith("v"):
        fmt_text = fmt_text[1:]
    version = 3 if fmt_text == "3" else 2
    card_id = str(meta.get("id") or "minimal")
    card_name = str(meta.get("name") or "最小测试卡")
    anim = None
    if pmx:
        name = os.path.basename(str(pmx).replace("\\", "/"))
        if name:
            anim = {"type": "pmx", "model": "pmx/" + name}
    if _SCENARIO == "clean":
        issues = [dict(_W3007), dict(_I5001)]
        if version == 3 and not (isinstance(live2d_hint, dict) and live2d_hint):
            issues.append(dict(_I8001))
        return _report(
            ok=True,
            parsable=True,
            importable=True,
            issues=issues,
            manifest=_manifest(
                voice=True,
                version=version,
                card_id=card_id,
                card_name=card_name,
                hint=live2d_hint,
                anim=anim,
            ),
        )
    issues = [dict(_E3006), dict(_W3007), dict(_W3005), dict(_I5001)]
    if version == 3 and not (isinstance(live2d_hint, dict) and live2d_hint):
        issues.append(dict(_I8001))
    return _report(
        ok=False,
        parsable=True,
        importable=False,
        issues=issues,
        manifest=_manifest(
            voice=False,
            version=version,
            card_id=card_id,
            card_name=card_name,
            hint=live2d_hint,
            anim=anim,
        ),
    )


def _lcard_report(path: str) -> dict:
    """按文件名给固定结果，覆盖 samples/ 里几种真实形态（含 v1 无语音双轨）。"""
    name = Path(str(path)).name.lower()

    if "legacy-v1-no-voice" in name or "v1-no-voice" in name:
        return _report(
            ok=False,
            parsable=True,
            importable=False,
            issues=[dict(_E3006), dict(_I2003)],
            manifest=_manifest(voice=False),
        )
    if "legacy-v1-with-vits" in name:
        return _report(
            ok=True,
            parsable=True,
            importable=True,
            issues=[dict(_I2003), dict(_W3003)],
            manifest=_manifest(voice=True),
        )
    if "missing-manifest" in name:
        return _report(
            ok=False,
            parsable=False,
            importable=False,
            issues=[
                _issue(
                    {
                        "code": "E1002",
                        "level": "error",
                        "path": "manifest.json",
                        "message": "压缩包里找不到 manifest.json（新格式）或 card.json（旧格式），不是有效的角色卡",
                        "hint": "确认压缩包根目录有 manifest.json，不要多套一层文件夹。",
                    }
                )
            ],
            manifest=None,
        )
    if "bad-id" in name:
        return _report(
            ok=False,
            parsable=True,
            importable=False,
            issues=[
                _issue(
                    {
                        "code": "E2006",
                        "level": "error",
                        "path": "manifest.json",
                        "message": "id「星野爱」不合法（只允许小写字母、数字、下划线、短横线，≤32 字符）",
                        "hint": "把 id 改成 ASCII，例如 hoshino_ai。",
                    }
                )
            ],
            manifest=_manifest(voice=True),
        )

    # 默认（minimal.lcard 以及本 mock 自己打出来的卡）：可解析、可导入，只有提示。
    return _report(
        ok=True,
        parsable=True,
        importable=True,
        issues=[dict(_I5001), dict(_I5002)],
        manifest=_manifest(voice=True),
    )


# --------------------------------------------------------------------------
# 对外 API（与真实核心引擎同签名）
# --------------------------------------------------------------------------


def validate(
    path: str,
    *,
    mode: str = "auto",
    target_dir: str | None = None,
    meta: dict | None = None,
    fmt: str | None = None,
    pmx: str | None = None,
    live2d_hint: dict | None = None,
) -> dict:
    mode = (mode or "auto").lower()
    if mode in ("lcard", "auto") and str(path).lower().endswith(".lcard"):
        report = _lcard_report(str(path))
    elif mode == "lcard":
        report = _lcard_report(str(path))
    else:
        report = _dir_report(meta=meta, fmt=fmt, pmx=pmx, live2d_hint=live2d_hint)
    if not Path(str(path)).exists():
        # 与真 core 对齐：路径不存在时仍然返回结构化报告，不抛裸异常。
        report = _report(
            ok=False,
            parsable=False,
            importable=False,
            issues=[
                _issue(
                    {
                        "code": "E1001",
                        "level": "error",
                        "path": "",
                        "message": f"路径不存在，无法读取：{path}",
                        "hint": "确认文件夹或 .lcard 文件的路径后重试。",
                    }
                )
            ],
            manifest=None,
        )
    return report


def _build_manifest(
    src: Path,
    meta: dict | None,
    *,
    fmt: str | None = None,
    pmx: str | None = None,
    live2d_hint: dict | None = None,
) -> dict:
    meta = meta or {}
    folder = src.name if src.name else "card"

    contents: dict = {}
    fmt_text = str(fmt if fmt is not None else meta.get("format") or "").strip().lower()
    if fmt_text.startswith("v"):
        fmt_text = fmt_text[1:]
    pmx_spec = pmx if pmx is not None else meta.get("pmx")
    hint = live2d_hint if isinstance(live2d_hint, dict) else meta.get("live2d_hint")
    gltf_files = []
    if src.is_dir():
        gltf_files = sorted(
            p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in (".gltf", ".glb")
        )
    if fmt_text == "3":
        version = 3
        # fmt="3" 但既没有 pmx / gltf 也没有 hint：仍是 v3（纯语音卡）
    elif fmt_text == "2":
        version = 2
    else:
        version = 3 if (pmx_spec or gltf_files) else 2

    avatar_entry = None
    entries = sorted(src.rglob("*.model3.json")) if src.is_dir() else []
    if entries:
        avatar_entry = entries[0].relative_to(src).as_posix()
    if version == 2 and avatar_entry:
        contents["avatar"] = {
            "type": "live2d",
            "entry": avatar_entry,
            "viewHint": str(meta.get("viewHint") or meta.get("view_hint") or "auto"),
        }
    if version == 3:
        anim = None
        if pmx_spec:
            name = os.path.basename(str(pmx_spec).replace("\\", "/"))
            if name:
                anim = {"type": "pmx", "model": "pmx/" + name}
        elif gltf_files:
            try:
                rel = gltf_files[0].relative_to(src).as_posix()
            except ValueError:
                rel = gltf_files[0].name
            anim = {"type": "gltf", "model": rel}
        if anim:
            contents["anim"] = anim
        if isinstance(hint, dict) and hint:
            contents["live2dHint"] = {
                key: value
                for key, value in hint.items()
                if key
                in (
                    "names",
                    "motionGroups",
                    "paramSig",
                    "textureCount",
                    "preferredModelId",
                    "params",
                    "paramSource",
                )
            }
    if (src / "vits" / "meta.json").exists():
        try:
            meta_json = json.loads((src / "vits" / "meta.json").read_text(encoding="utf-8"))
            sample_rate = int(meta_json.get("sample_rate") or 22050)
        except Exception:
            sample_rate = 22050
        contents["voice"] = {"dir": "vits", "sampleRate": sample_rate}
    else:
        # 目录模式没有语音时，mock 仍然打出一张卡；真 core 会拒绝出包。
        contents["voice"] = {"dir": "vits", "sampleRate": 22050}

    if (src / "persona.txt").exists():
        contents["persona"] = "persona.txt"
    if (src / "lines.json").exists():
        contents["lines"] = "vits/lines.json"

    return {
        "format": "lcard",
        "version": version,
        "id": str(meta.get("id") or folder.lower()),
        "name": str(meta.get("name") or folder),
        "subtitle": str(meta.get("subtitle") or ""),
        "author": str(meta.get("author") or ""),
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "contents": contents,
    }


def pack(
    src_dir: str,
    out_path: str,
    *,
    meta: dict | None = None,
    progress=None,
    cancel=None,
    fmt: str | None = None,
    pmx: str | None = None,
    live2d_hint: dict | None = None,
) -> dict:
    """模拟打包：真实写 zip（清单 + 小文件），真实回调进度，可取消。"""
    src = Path(src_dir)
    out = Path(out_path)
    files: list[Path] = []
    if src.is_dir():
        files = sorted(p for p in src.rglob("*") if p.is_file())

    manifest = _build_manifest(src, meta, fmt=fmt, pmx=pmx, live2d_hint=live2d_hint)
    version = int(manifest.get("version") or 2)
    report_json = None
    if version >= 3:
        pmx_spec = pmx if pmx is not None else (meta or {}).get("pmx")
        source_name = os.path.basename(str(pmx_spec).replace("\\", "/")) if pmx_spec else ""
        report_json = {
            "version": 1,
            "source": {"pmx": source_name, "sizeBytes": 0},
            "counts": {
                "vertices": 0,
                "triangles": 0,
                "materials": 0,
                "bones": 0,
                "morphs": 0,
                "rigidBodies": 0,
                "joints": 0,
            },
            "textures": {
                "used": 0,
                "loaded": 0,
                "missing": [],
                "converted": 0,
                "bytesBefore": 0,
                "bytesAfter": 0,
                "bytesDecoded": 0,
                "oversize": [],
            },
            "coverage": {"keyBones": "0/6", "blink": False, "mouth": False, "blush": False},
            "warnings": [],
            "errors": [],
        }

    # 进度总量按源文件真实字节算（用户看到的数字才有意义）；分块保证大文件
    # 也能持续刷新，同时把模拟耗时控制在 1 秒内，方便反复冒烟。
    total = sum(p.stat().st_size for p in files) or len(manifest) or 1
    steps: list[tuple[str, float]] = []
    for p in files:
        size = float(p.stat().st_size)
        rel = p.relative_to(src).as_posix()
        if size <= 0:
            steps.append((rel, 1.0))
        elif size > 1024 * 1024:
            chunks = 8
            for _ in range(chunks):
                steps.append((rel, size / chunks))
        else:
            steps.append((rel, size))
    if not steps:
        steps = [("manifest.json", float(total))]

    done = 0.0
    cancelled = False
    out.parent.mkdir(parents=True, exist_ok=True)

    def check_cancel() -> bool:
        return bool(cancel and cancel())

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, amount in steps:
            if check_cancel():
                cancelled = True
                break
            time.sleep(0.02)
            done += amount
            if progress is not None:
                try:
                    progress(int(done), int(total), name)
                except Exception:
                    pass
        if not cancelled:
            # 清单放第一个条目（格式建议）
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
            )
            entries = 1
            if report_json is not None:
                zf.writestr(
                    "report.json",
                    json.dumps(report_json, ensure_ascii=False, indent=2).encode("utf-8"),
                )
                entries += 1
            for p in files:
                rel = p.relative_to(src).as_posix()
                data = b""
                try:
                    if p.stat().st_size <= 256 * 1024:
                        data = p.read_bytes()
                except OSError:
                    data = b""
                zf.writestr(rel, data)
                entries += 1
            # 模拟打包器第 4 步：把根 lines.json 镜像到 vits/lines.json
            lines = src / "lines.json"
            if lines.is_file() and not (src / "vits" / "lines.json").exists():
                try:
                    zf.writestr("vits/lines.json", lines.read_bytes())
                    entries += 1
                except OSError:
                    pass
            if version >= 3:
                pmx_spec = pmx if pmx is not None else (meta or {}).get("pmx")
                if pmx_spec:
                    try:
                        pmx_path = Path(str(pmx_spec))
                        if pmx_path.is_file() and pmx_path.stat().st_size <= 16 * 1024 * 1024:
                            zf.writestr("pmx/" + pmx_path.name, pmx_path.read_bytes())
                            entries += 1
                    except OSError:
                        pass
        else:
            entries = 0

    if cancelled:
        try:
            out.unlink()
        except OSError:
            pass
        return {
            "ok": False,
            "cancelled": True,
            "out_path": str(out),
            "bytes": 0,
            "entries": 0,
            "report": None,
        }

    size = out.stat().st_size
    return {
        "ok": True,
        "out_path": str(out),
        "bytes": size,
        "entries": entries,
        "report": _lcard_report(str(out)),
        "source_report": None,
        "error": None,
        "report_json": report_json,
        "manifest_version": version,
    }


def hint_from_live2d(model_dir: str) -> dict:
    """MOCK 的 hint：live2dkit 可用就转调它，否则明确返回不可用。"""
    try:
        import live2dkit  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001
        return {
            "ok": False,
            "hint": None,
            "error": "live2dkit 不可用（MOCK 示例数据）",
            "error_kind": "live2dkit_missing",
        }
    try:
        hint = live2dkit.build_hint(str(model_dir))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "hint": None, "error": str(exc), "error_kind": "io"}
    if not isinstance(hint, dict) or not hint:
        return {
            "ok": False,
            "hint": None,
            "error": "live2dkit.build_hint 返回空结果",
            "error_kind": "io",
        }
    return {"ok": True, "hint": hint, "error": "", "error_kind": ""}


def inspect(lcard_path: str) -> dict:
    """返回 report + 包结构摘要；解不开 zip 时照常返回（不抛异常）。"""
    path = Path(lcard_path)
    report = _lcard_report(str(path))
    entries = 0
    uncompressed = 0
    manifest = None
    top_level: list[str] = []

    try:
        if path.is_file():
            with zipfile.ZipFile(path) as zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                entries = len(infos)
                uncompressed = sum(i.file_size for i in infos)
                names = [i.filename for i in infos]
                top_level = sorted({n.split("/")[0] for n in names if n.split("/")[0]})[:20]
                if "manifest.json" in names:
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8-sig"))
    except Exception:
        pass

    result = dict(report)
    result.update(
        {
            "path": str(path),
            "bytes": path.stat().st_size if path.is_file() else 0,
            "entries": entries,
            "uncompressed_bytes": uncompressed,
            "manifest": manifest,
            "top_level": top_level,
        }
    )
    return result


def unpack(lcard_path: str, dest_dir: str) -> dict:
    """真实解包（mock 下尽力而为），供 GUI 的「解包到…」按钮演示。"""
    out = Path(dest_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(lcard_path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            zf.extractall(out)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": f"解包失败：{exc}",
            "out_path": str(out),
            "dest_dir": str(out),
            "entries": 0,
            "bytes": 0,
        }
    return {
        "ok": True,
        "out_path": str(out),
        "dest_dir": str(out),
        "entries": len(infos),
        "bytes": sum(i.file_size for i in infos),
    }


__all__ = [
    "IS_MOCK",
    "MOCK_NOTE",
    "validate",
    "pack",
    "unpack",
    "inspect",
    "hint_from_live2d",
    "set_scenario",
    "get_scenario",
]
