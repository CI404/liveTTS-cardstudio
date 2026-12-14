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

#: 顶层第一个参数命中这些子命令时走 CLI（cli.py），否则走 GUI（gui/app.py）。
CLI_COMMANDS = ("validate", "pack", "unpack", "inspect", "match-live2d")
HELP_FLAGS = ("--help", "-h")

USAGE = """CardStudio 用法：

  CardStudio.exe [GUI 参数]                 启动图形界面
  CardStudio.exe <子命令> [参数...]         命令行模式

CLI 子命令（退出码：0 成功 / 1 校验失败 / 2 参数错误 / 3 IO 错误）：
  validate <path> [--mode auto|lcard|dir] [--json]
  pack <src> -o <out.lcard> [--id X] [--name Y] [--subtitle Z] [--author W]
             [--view-hint bust|full] [--format auto|2|3] [--pmx <pmx>]
             [--hint-from <live2d 目录>] [--json]
  unpack <lcard> -d <dir> [--json]
  inspect <lcard> [--json]
  match-live2d --card <card.lcard|dir> --models <live2d 目录>
               --out <bindings.json> [--json]

查看某个子命令的详细参数：CardStudio.exe <子命令> --help

GUI 参数（不带子命令时直接启动界面，例如 --smoke）：
  --smoke / --smoke-pack / --smoke-cancel / --scenario <name> / --real / --screenshot <png>
"""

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


def _argv_list(argv):
    """把 ``main(argv)`` 的参数统一成 list（None = 取 sys.argv[1:]）。"""
    if argv is None:
        return list(sys.argv[1:])
    return list(argv)


def is_cli_command(argv=None) -> bool:
    """第一个参数是否为 CLI 子命令（validate/pack/unpack/inspect/match-live2d）。"""
    args = _argv_list(argv)
    return bool(args) and args[0] in CLI_COMMANDS


def _is_cli_like(argv) -> bool:
    """CLI 子命令或顶层 --help / -h：横幅只写日志，保持 stdout 干净可被脚本解析。"""
    args = _argv_list(argv)
    return bool(args) and (args[0] in CLI_COMMANDS or args[0] in HELP_FLAGS)


def _attach_console_for_cli() -> None:
    """冻结的 ``--windowed`` EXE 被控制台直接启动时原本没有 stdout/stderr。

    GUI 双击/脱离控制台时 ``AttachConsole`` 会失败（保持只写日志）；脚本重定向时
    句柄本来就存在（``_streams_were_missing`` 为空），不会替换 stdout，--json 仍纯净。
    这是 CLI 子命令的体验补强：失败不影响分发与退出码。
    """
    if not getattr(sys, "frozen", False) or not _streams_were_missing:
        return
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return
    except Exception:  # noqa: BLE001 - 非 Windows / 没有父控制台
        return
    try:
        console = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return
    for name in _streams_were_missing:
        current = getattr(sys, name, None)
        setattr(sys, name, _Tee(console, current) if current is not None else console)


def main(argv=None) -> int:
    """分发：子命令 → cli.main（退出码 0/1/2/3）；否则 → GUI（--smoke 等原样透传）。"""
    args = _argv_list(argv)
    if args and (args[0] in HELP_FLAGS or args[0] in CLI_COMMANDS):
        _attach_console_for_cli()
    if args and args[0] in HELP_FLAGS:
        print(USAGE)
        return 0
    if args and args[0] in CLI_COMMANDS:
        from cli import main as cli_main

        return int(cli_main(args) or 0)
    from gui.app import main as gui_main

    return int(gui_main(args) or 0)


def _banner(stream=None) -> None:
    missing = ",".join(_streams_were_missing) or "none"
    print(
        "[entry] CardStudio 启动："
        f"frozen={bool(getattr(sys, 'frozen', False))}，"
        f"exe={sys.executable}，"
        f"py={sys.version.split()[0]}，"
        f"argv={sys.argv[1:]}，"
        f"sys.stdout/stderr 原本缺失={missing}，"
        f"时间={time.strftime('%Y-%m-%d %H:%M:%S')}",
        file=stream if stream is not None else sys.stdout,
        flush=True,
    )


if __name__ == "__main__":
    _attach_streams()
    _bootstrap_path()
    if _is_cli_like(sys.argv[1:]):
        # 子命令 / 顶层 help：横幅只进日志（避免污染 --json 的 stdout）
        if _log_file is not None:
            _banner(_log_file)
    else:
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
