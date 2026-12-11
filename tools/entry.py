#!/usr/bin/env python3
"""CardStudio 的 EXE 打包入口（薄壳）。

为什么需要这一层（而不是直接拿 ``gui/app.py`` 当 PyInstaller 入口）：

* 直接拿 ``gui/app.py`` 当入口，``gui/`` 会被当成顶层包，``from core import api``
  这类跨包导入在冻结后容易错位；薄壳放在项目根，保证 ``cardstudio`` 在
  ``sys.path`` 上，源码态和冻结态走同一条导入路径。
* ``--windowed`` 冻结后 ``sys.stdout`` / ``sys.stderr`` 是 ``None``，``gui/app.py``
  里大量的 ``print()`` 会抛 ``AttributeError`` 直接打断冒烟流程。``gui/`` 是别人的
  写作用域不能改，所以在这一层把输出旁路到 UTF-8 日志文件里，``print()`` 就安全了。

约束：只用标准库；不 import gui/core 的任何东西在此之前（避免提前触发 tkinter 初始化）。
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

# 项目根（源码态）。冻结后这个目录不存在也没关系——模块已经在 EXE 里了。
# 按脚本位置推导（tools/ 的上一级），不要写死绝对路径 —— 否则仓库复制到
# 别的目录、或别人 clone 下来，源码态就起不来。
ROOT = Path(__file__).resolve().parent.parent

# 日志：冒烟脚本用 CARDSTUDIO_LOG 指定，默认写到 exe 同目录（不可写则回落到 TEMP）。
LOG_ENV = "CARDSTUDIO_LOG"
LOG_NAME = "CardStudio.log"

_log_file = None
_streams_were_missing = []


def _open_log():
    """打开日志文件；任何失败都返回 None（绝不因为日志让程序起不来）。"""
    candidates = []
    explicit = os.environ.get(LOG_ENV, "").strip()
    if explicit:
        candidates.append(Path(explicit))
    if getattr(sys, "frozen", False):
        # 默认写到 %LOCALAPPDATA%\\CardStudio\\：单文件 EXE 常被放在桌面，
        # 不该在旁边丢日志；exe 同目录作为第二选择（便携盘/只读系统盘兜底）。
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(Path(local) / "CardStudio" / LOG_NAME)
        try:
            candidates.append(Path(sys.executable).resolve().parent / LOG_NAME)
        except Exception:  # noqa: BLE001
            pass
    candidates.append(Path(os.environ.get("TEMP") or os.getcwd()) / LOG_NAME)
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            stream = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
        except Exception:  # noqa: BLE001
            continue
        print(f"[entry] 日志：{path}", file=stream, flush=True)
        return stream
    return None


class _Tee:
    """把写操作同时发给控制台（若存在）和日志文件。print() 只需要 write/flush。"""

    def __init__(self, *streams):
        self._streams = [s for s in streams if s is not None]

    def write(self, text):
        for stream in self._streams:
            try:
                stream.write(text)
            except Exception:  # noqa: BLE001
                pass
        return len(text)

    def flush(self):
        for stream in self._streams:
            try:
                stream.flush()
            except Exception:  # noqa: BLE001
                pass

    def reconfigure(self, **kwargs):
        # gui/app.py 会把 stdout/stderr reconfigure 成 utf-8；这里必须转发下去，
        # 否则底层仍是 ANSI(936) 编码，中文会变成乱码。
        for stream in self._streams:
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is None:
                continue
            try:
                reconfigure(**kwargs)
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False

    @property
    def encoding(self):
        return "utf-8"

    def fileno(self):
        for stream in self._streams:
            try:
                return stream.fileno()
            except Exception:  # noqa: BLE001
                continue
        raise OSError("no fileno")


def _attach_streams() -> None:
    """windowed 冻结态补上 stdout/stderr；有控制台时做双向 tee 以便取证。"""
    global _log_file
    # 先把已有流切到 UTF-8（项目约定：日志一律 UTF-8），再包 tee；
    # 否则继承来的控制台句柄按 ANSI(936) 编码，中文会乱码。
    for name in ("stdout", "stderr"):
        current = getattr(sys, name, None)
        reconfigure = getattr(current, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    _log_file = _open_log()
    for name in ("stdout", "stderr"):
        current = getattr(sys, name, None)
        if current is None:
            _streams_were_missing.append(name)
        if _log_file is None:
            if current is None:
                # 连日志都开不出来：塞一个黑洞，避免 print() 把界面打断。
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            continue
        if current is None:
            setattr(sys, name, _log_file)
        else:
            setattr(sys, name, _Tee(current, _log_file))


def _bootstrap_path() -> None:
    """把项目根放进 sys.path（源码态放在最前；冻结态放最后，别抢打包进来的模块）。"""
    try:
        if not ROOT.is_dir():
            return
        root = str(ROOT)
        if root in sys.path:
            return
        if getattr(sys, "frozen", False):
            sys.path.append(root)
        else:
            sys.path.insert(0, root)
    except Exception:  # noqa: BLE001
        pass


def main(argv=None) -> int:
    from gui.app import main as gui_main

    return int(gui_main(argv) or 0)


def _banner() -> None:
    missing = ",".join(_streams_were_missing) or "none"
    print(
        "[entry] CardStudio 启动："
        f"frozen={bool(getattr(sys, 'frozen', False))}，"
        f"exe={sys.executable}，"
        f"py={sys.version.split()[0]}，"
        f"argv={sys.argv[1:]}，"
        f"sys.stdout/stderr 原本缺失={missing}，"
        f"时间={time.strftime('%Y-%m-%d %H:%M:%S')}",
        flush=True,
    )


if __name__ == "__main__":
    _attach_streams()
    _bootstrap_path()
    _banner()
    try:
        code = main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - 冻结态窗口程序要把崩溃写进日志
        traceback.print_exc()
        code = 1
    finally:
        for name in ("stdout", "stderr"):
            stream = getattr(sys, name, None)
            try:
                if stream is not None:
                    stream.flush()
            except Exception:  # noqa: BLE001
                pass
    sys.exit(code)
