#!/usr/bin/env python3
"""CardStudio 主窗口（T3 tkinter 图形界面）。

职责：
* 高 DPI / 中文字体 / 主题初始化；
* 选择后端：优先真实核心引擎，失败回落 ``gui.mock_core`` 并在标题栏标 (MOCK)；
* 两个标签页（打包 / 体检已有卡）与全局状态栏、菜单；
* ``--smoke`` 无人值守冒烟（建真实窗口 → 填数据 → 截图 → 退出）。

界面只通过核心引擎的四个公开函数取数据，不 import core 的内部模块。
"""

from __future__ import annotations

import sys

# 在 Windows 控制台/重定向场景下防止中文输出抛 UnicodeEncodeError。
# pythonw 下 sys.stdout 可能为 None，所以两处都要判空。
for _stream in ("stdout", "stderr"):
    _s = getattr(sys, _stream, None)
    if _s is not None and hasattr(_s, "reconfigure"):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

import argparse
import ctypes
import json
import os
import shutil
import tempfile
import time
import traceback
from pathlib import Path

# 允许两种运行方式：`python gui/app.py`（脚本）与 `python -m gui.app`（包）。
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

from gui import theme  # noqa: E402
from gui import widgets  # noqa: E402
from gui.guide import AUTO_STEPS, MINIMAL_TREE, PREPARE_NOTES  # noqa: E402
from gui.inspect_tab import InspectTab  # noqa: E402
from gui.pack_tab import PackTab  # noqa: E402
# 二级向导模块显式导入：tools/build_exe.ps1 的 hidden-import 列表里没有 gui.wizard，
# 而本任务不能改 tools/；显式导入让 PyInstaller 一定会把它打进 EXE。
from gui.wizard import PackWizard  # noqa: E402,F401
from gui.screenshot import capture_window_png  # noqa: E402
from gui.widgets import GhostButton, Pill, SegmentedTabs  # noqa: E402

APP_TITLE = "CardStudio — 角色卡打包工具"
VERSION = "2.2"


# ---------------------------------------------------------------------------
# 环境初始化
# ---------------------------------------------------------------------------


def make_dpi_aware() -> int:
    """声明 DPI 感知并返回系统 DPI（非 Windows / 老系统回退 96）。

    必须在创建 Tk() 之前调用，否则 Tk 会按 96dpi 建窗口，150% 缩放的机器上
    整个界面会糊成一片。
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except Exception:  # noqa: BLE001 - 非 Windows / 旧系统忽略
        pass
    try:
        return int(ctypes.windll.user32.GetDpiForSystem())
    except Exception:  # noqa: BLE001
        return 96


def load_backend(*, force_mock: bool = False, allow_fallback: bool = True):
    """返回 (backend, is_mock, 后端名称)。真实核心引擎优先，失败回落 mock。

    第三个值只用于界面展示（「关于」对话框里的「后端：…」），
    所以必须是用户看得懂的话，不能写模块名。

    这里捕获 Exception 而不是仅 ImportError：core/ 正在被另一个子项目并发写入，
    可能出现"文件存在但语法不全/函数缺失"的中间态，此时界面也应该能起来。
    """
    if not force_mock:
        try:
            from core import api as api_module  # type: ignore[import-not-found]

            required = ("validate", "pack", "unpack", "inspect")
            missing = [name for name in required if not callable(getattr(api_module, name, None))]
            if missing:
                raise ImportError("核心引擎缺少函数：" + "、".join(missing))
            return api_module, False, "本地引擎"
        except Exception as exc:  # noqa: BLE001
            print(f"[backend] 核心引擎不可用（{type(exc).__name__}: {exc}），回落到示例数据")
            if not allow_fallback:
                raise
    try:
        from gui import mock_core as mock_module
    except ImportError:  # pragma: no cover
        import mock_core as mock_module  # type: ignore[no-redef]
    return mock_module, True, "示例数据"


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------


class CardStudioApp(tk.Tk):
    def __init__(self, backend, is_mock: bool, backend_note: str, *, dpi: int = 96, smoke: bool = False):
        super().__init__()
        self.backend = backend
        self.is_mock = is_mock
        self.backend_note = backend_note
        self.samples_dir = str(_ROOT / "samples")
        self.smoke = smoke

        self._smoke_ok = False
        self._smoke_screenshot = ""
        self._smoke_do_pack = False
        self._smoke_cancel = False
        self._smoke_v3 = False
        self._smoke_v3_skipped = False
        self._smoke_language_requested = False
        self._smoke_language_done = False
        self._smoke_match_packing = False
        self._smoke_match_done = False
        self._smoke_temp_dirs: list[str] = []
        self._smoke_deadline = 0.0

        self._setup_scale(dpi)
        self._setup_window()
        self._setup_style()
        self._build_layout()
        self._build_menu()
        # 用 <Map> 而不是 after(10)：绑定随窗口一起销毁，不会在快速关闭时
        # 留下"invalid command name"的 Tcl 噪音；从最小化恢复时重设一次也无害。
        self.bind("<Map>", lambda _e: self._apply_dark_titlebar(), add="+")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.set_status("就绪：先选素材文件夹，或切到「体检已有卡」看看手里的 .lcard。")

    # ---- 初始化 -------------------------------------------------------

    def _setup_scale(self, dpi: int) -> None:
        dpi = int(dpi) if dpi and dpi > 0 else 96
        try:
            self.tk.call("tk", "scaling", dpi / 72.0)  # 点 → 像素
        except tk.TclError:
            pass
        # 窗口几何按 DPI 比例放大（字体已由 tk scaling 放大，这样两者同步）；
        # 超过 150% 不再放大，避免小屏塞不下。
        theme.SCALE = max(1.0, min(1.5, dpi / 96.0))

    def _setup_window(self) -> None:
        title = APP_TITLE + ("  (MOCK)" if self.is_mock else "")
        self.title(title)
        self.configure(bg=theme.BG)
        width = int(900 * theme.SCALE)
        height = int(680 * theme.SCALE)
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = min(width, int(screen_w * 0.92))
        height = min(height, int(screen_h * 0.9))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")
        # 最小尺寸按 900x680 的设计尺寸缩放，同时不超过屏幕的 90%，
        # 避免 150% DPI 的小屏笔记本上窗口比屏幕还大。
        self.minsize(
            min(int(900 * theme.SCALE), int(screen_w * 0.9)),
            min(int(680 * theme.SCALE), int(screen_h * 0.85)),
        )

        # 中文字体：优先 Microsoft YaHei UI，其次 Microsoft YaHei / SimHei。
        family = theme.pick_family(self)
        try:
            families = set(tkfont_families(self))
        except Exception:  # noqa: BLE001
            families = set()
        mono = "Consolas" if "Consolas" in families else family
        theme.use_family(family, mono)
        theme.apply_named_fonts(self, family)
        self._load_brand_assets()

    def _load_brand_assets(self) -> None:
        """窗口图标 + 顶栏 logo。

        图标是 tools/icon-src.png（1024px）。Tk 只能整倍数 subsample，
        所以按目标像素算一个整数倍率；文件缺失/格式不支持就跳过，
        顶栏退回自绘标记，绝不让界面因为缺图标起不来。
        """
        self._logo_photo = None
        ico = _ROOT / "tools" / "CardStudio.ico"
        if ico.is_file():
            try:
                self.iconbitmap(str(ico))
            except tk.TclError:
                pass
        png = _ROOT / "tools" / "icon-src.png"
        if not png.is_file():
            return
        try:
            image = tk.PhotoImage(file=str(png))
            target = max(8, theme.px(30))
            factor = max(1, int(round(image.width() / float(target))))
            if factor > 1:
                image = image.subsample(factor, factor)
            self._logo_photo = image
        except (tk.TclError, OSError, ValueError):
            self._logo_photo = None

    def _apply_dark_titlebar(self) -> None:
        """让 Windows 标题栏也变深色（委托给 widgets，对话框也用同一份实现）。"""
        widgets.apply_dark_titlebar(self)

    def _setup_style(self) -> None:
        self._setup_style_ttk()

    def _setup_style_ttk(self) -> None:
        # 真正的控件已全部自绘；ttk 只负责滚动条，这里把它染深。
        theme.init_ttk(self)
        base = theme.BODY
        try:
            self.option_add("*Font", base)
        except tk.TclError:
            pass

    def _build_layout(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()

        self.notebook = SegmentedTabs(self)
        self.notebook.grid(row=1, column=0, sticky="nsew")
        self.pack_tab = PackTab(self.notebook.body, backend=self.backend, app=self)
        self.inspect_tab = InspectTab(self.notebook.body, backend=self.backend, app=self)
        self.notebook.add(self.pack_tab, text="打包")
        self.notebook.add(self.inspect_tab, text="体检已有卡")

        self._build_statusbar()

    # ---- 顶栏 ---------------------------------------------------------

    def _build_header(self) -> None:
        header = tk.Frame(self, bg=theme.PANEL, height=theme.px(56))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_rowconfigure(0, weight=1)
        header.grid_rowconfigure(1, weight=1)
        header.grid_columnconfigure(2, weight=1)
        self._header = header

        rule = tk.Frame(header, bg=theme.LINE, height=max(1, theme.px(1)))
        rule.place(relx=0, rely=1.0, anchor="sw", relwidth=1.0)

        logo = self._build_logo(header)
        logo.grid(
            row=0, column=0, rowspan=2, sticky="w",
            padx=(theme.px(20), theme.px(12)),
        )

        titlebox = tk.Frame(header, bg=theme.PANEL)
        titlebox.grid(row=0, column=1, rowspan=2, sticky="w")
        tk.Label(
            titlebox, text="CardStudio", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.H1, anchor="w",
        ).pack(anchor="w")
        tk.Label(
            titlebox, text="角色卡打包工具 · 纯本地处理", bg=theme.PANEL,
            fg=theme.TEXT_SUB, font=theme.SMALL, anchor="w",
        ).pack(anchor="w")

        right = tk.Frame(header, bg=theme.PANEL)
        right.grid(row=0, column=2, rowspan=2, sticky="e", padx=(0, theme.px(20)))
        # 菜单入口放在顶栏里：Windows 原生菜单栏是系统画的，无法染深，
        # 会在深色界面上留下一条刺眼的白带（见 _build_menu 的说明）。
        self._menu_bar = tk.Frame(right, bg=theme.PANEL)
        self._menu_bar.pack(side="left", padx=(0, theme.px(18)))

        if self.is_mock:
            badge_text, badge_fg, badge_bg, badge_border = (
                "MOCK 示例数据", theme.WARN, theme.WARN_BG, theme.WARN,
            )
        else:
            badge_text, badge_fg, badge_bg, badge_border = (
                "真实核心引擎", theme.ACCENT, theme.PANEL_2, theme.ACCENT,
            )
        Pill(
            right, text=badge_text, fg=badge_fg, fill=badge_bg, border=badge_border,
            font=theme.SMALL, height=26, padx=12, surface=theme.PANEL,
        ).pack(side="left")

    def _build_logo(self, parent) -> tk.Misc:
        if self._logo_photo is not None:
            return tk.Label(
                parent, image=self._logo_photo, bg=theme.PANEL, bd=0, highlightthickness=0,
            )
        # 兜底：和 App 图标同构的自绘小标记（深底 + 线框卡片 + 薄荷绿点缀）
        size = float(theme.px(30))
        canvas = tk.Canvas(
            parent, width=theme.px(30), height=theme.px(30),
            bg=theme.PANEL, highlightthickness=0, bd=0, takefocus=0,
        )
        line = max(1, theme.px(2))
        canvas.create_polygon(
            widgets.rounded_rect_points(0, 0, size, size, size * 0.24),
            smooth=True, fill=theme.PANEL_2, outline=theme.LINE,
        )
        canvas.create_polygon(
            widgets.rounded_rect_points(size * 0.24, size * 0.3, size * 0.62, size * 0.7, size * 0.1),
            smooth=True, fill="", outline=theme.TEXT, width=line,
        )
        canvas.create_polygon(
            widgets.rounded_rect_points(size * 0.62, size * 0.44, size * 0.82, size * 0.5, size * 0.03),
            smooth=True, fill=theme.ACCENT, outline="",
        )
        return canvas

    # ---- 状态栏 -------------------------------------------------------

    def _build_statusbar(self) -> None:
        bar = tk.Frame(self, bg=theme.PANEL, height=theme.px(24))
        bar.grid(row=2, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        rule = tk.Frame(bar, bg=theme.LINE, height=max(1, theme.px(1)))
        rule.place(relx=0, rely=0, anchor="nw", relwidth=1.0)

        self.status_var = tk.StringVar(value="就绪。")
        tk.Label(
            bar, textvariable=self.status_var, anchor="w", bg=theme.PANEL,
            fg=theme.TEXT_SUB, font=theme.SMALL, padx=theme.px(14),
        ).grid(row=0, column=0, sticky="ew")
        tk.Label(
            bar,
            # 用户可见的措辞：不暴露内部模块名。
            # 后端来源仍只看 is_mock 这一个标志，不新增状态源。
            text=("示例数据" if self.is_mock else "本地引擎") + " ｜ 仅本地处理，不联网",
            anchor="e", bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL,
            padx=theme.px(14),
        ).grid(row=0, column=1, sticky="e")

    def _build_menu(self) -> None:
        """菜单挂在顶栏上，用自绘标签 + Tk 弹出菜单（可以完全染深）。

        为什么不用 ``self.configure(menu=menubar)``：Windows 的菜单栏由系统绘制，
        ``*Menu.background`` 之类的选项对它无效，深色界面上会留一条白带。
        Tk 的 *弹出菜单* 是自己画的（颜色可控），所以只把菜单条本身换成标签。
        菜单项与命令保持原样（选择素材文件夹 / 打开 .lcard / 退出 / 素材清单 / 关于）。
        """
        file_menu = tk.Menu(self, tearoff=False)
        file_menu.add_command(label="开始打包…", command=self.pack_tab.open_wizard)
        file_menu.add_command(label="打开 .lcard…", command=self.inspect_tab.choose_file)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self._on_close)

        help_menu = tk.Menu(self, tearoff=False)
        help_menu.add_command(label="最小素材清单", command=self.show_guide_dialog)
        help_menu.add_command(label="关于 CardStudio", command=self._show_about)

        self._menus = {"文件": file_menu, "帮助": help_menu}
        self._menu_button(self._menu_bar, "文件", file_menu)
        self._menu_button(self._menu_bar, "帮助", help_menu)

    def _menu_button(self, parent, text: str, menu: tk.Menu) -> None:
        self._style_menu(menu)
        label = tk.Label(
            parent,
            text=text,
            bg=theme.PANEL,
            fg=theme.TEXT_SUB,
            font=theme.SMALL,
            padx=theme.px(8),
            pady=theme.px(3),
            cursor="hand2",
        )
        label.pack(side="left", padx=(0, theme.px(2)))
        label.bind("<Enter>", lambda _e: label.configure(fg=theme.TEXT))
        label.bind("<Leave>", lambda _e: label.configure(fg=theme.TEXT_SUB))
        label.bind("<Button-1>", lambda _e, m=menu, w=label: self._post_menu(m, w))

    @staticmethod
    def _style_menu(menu: tk.Menu) -> None:
        menu.configure(
            bg=theme.PANEL,
            fg=theme.TEXT,
            activebackground=theme.PANEL_2,
            activeforeground=theme.TEXT,
            disabledforeground=theme.TEXT_DIM,
            selectcolor=theme.ACCENT,
            activeborderwidth=0,
            bd=0,
            relief="flat",
            font=theme.SMALL,
        )

    @staticmethod
    def _post_menu(menu: tk.Menu, anchor: tk.Misc) -> None:
        try:
            x = anchor.winfo_rootx()
            y = anchor.winfo_rooty() + anchor.winfo_height() + theme.px(2)
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    # ---- 对外接口（各页通过 app 引用调用） ----------------------------

    def set_status(self, text: str, kind: str = "info") -> None:
        self.status_var.set(text)

    def switch_to_pack(self) -> None:
        self.notebook.select(self.pack_tab)
        self.set_status("已切到「打包」页：点「开始打包」打开 5 步向导，按步骤走完即出包。")

    def refresh_inspect(self, out_path: str) -> None:
        """打包复校完成后，把主窗口「体检」页刷成刚出炉的产物。

        需求：关掉向导后「体检」页要已经是新产物 —— 所以不等用户关窗，
        产物复校一完成就异步体检它（token 机制保证旧请求会被新请求覆盖）。
        """
        try:
            self.inspect_tab.load_path(out_path)
        except Exception:  # noqa: BLE001 - 刷新失败不能影响打包结论
            traceback.print_exc()

    def show_guide_dialog(self) -> None:
        if getattr(self, "_guide_dialog", None) is not None:
            try:
                if self._guide_dialog.winfo_exists():
                    self._guide_dialog.lift()
                    return
            except tk.TclError:
                pass
        text = (
            MINIMAL_TREE
            + "\n\n"
            + PREPARE_NOTES
            + "\n\n"
            + AUTO_STEPS
            + "\n\n常见失败对照\n"
            "· 打出卡导入失败？先看「校验结果」里的 error，每一条都对应错误码表里的一条。\n"
            "· 旧卡能读不能导入？多半是 v1 没有自带语音（E3006），用「打包」页补 vits/ 重打包。\n"
            "· 台词不生效？运行时只读 vits/lines.json，打包器会自动把根 lines.json 镜像过去。"
        )
        self._guide_dialog = GuideDialog(self, title="最小素材清单", text=text)

    def _show_about(self) -> None:
        widgets.show_info(
            self,
            title="关于 CardStudio",
            message=(
                f"CardStudio 图形界面 v{VERSION}\n\n"
                f"后端：{self.backend_note}\n"
                f"样例目录：{self.samples_dir}\n\n"
                "本程序只在本机读写文件，不联网。"
            ),
        )

    def _on_close(self) -> None:
        busy = self.pack_tab.is_busy or self.inspect_tab.is_busy
        if busy and not self.smoke:
            if not widgets.confirm(
                self,
                title="仍在处理",
                message=(
                    "正在校验 / 打包 / 体检，确定要退出吗？\n"
                    "中途退出可能留下不完整的产物文件。"
                ),
                yes_text="退出",
                no_text="取消",
            ):
                return
        # 向导是 transient + grab_set 的二级窗口，主窗口退出前必须一起收掉，
        # 否则打包任务还在跑、窗口没了，回调会打到已销毁的控件上。
        wizard = self.pack_tab.wizard
        if wizard is not None:
            try:
                wizard.close(force=True)
            except tk.TclError:
                pass
        try:
            self.pack_tab.shutdown()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        self.destroy()

    # ---- 冒烟 ---------------------------------------------------------

    @property
    def smoke_ok(self) -> bool:
        return bool(self._smoke_ok)

    def start_smoke(
        self,
        *,
        screenshot: str = "",
        do_pack: bool = False,
        cancel: bool = False,
        v3: bool = False,
    ) -> None:
        """无人值守冒烟：填数据 → 打开向导 → 自动走完 → 截图 → 退出。

        时序全部用 after 串起来，不 sleep，能真实验证线程/队列/UI 刷新路径。
        向导是模态二级窗口，所以每一步都要显式 ``update()`` 才能截到子窗口。
        """
        self.smoke = True
        self._smoke_v3 = bool(v3)
        self._smoke_do_pack = bool(do_pack or v3)
        self._smoke_cancel = bool(cancel)
        self._smoke_v3_skipped = False
        self._smoke_language_requested = bool(v3)
        self._smoke_language_done = False
        self._smoke_match_packing = False
        self._smoke_match_done = False
        stem = "cardstudio-smoke"
        if self._smoke_cancel:
            stem += "-cancel"
        elif self._smoke_v3:
            stem += "-v3"
        elif do_pack:
            stem += "-pack"
        self._smoke_screenshot = screenshot or str(_HERE / "_smoke" / f"{stem}.png")
        self._smoke_ok = True
        self._smoke_errors: list[str] = []
        self._smoke_deadline = time.monotonic() + (40.0 if self._smoke_v3 else 25.0)
        self._smoke_reported = False
        self._smoke_started = False
        self._smoke_watchdog_after = None
        self._smoke_aborted = False
        # 看门狗：卡死要自己暴露，而不是挂在那里等超时杀进程。
        self._smoke_watchdog_after = self.after(
            30000 if self._smoke_v3 else 20000, self._smoke_watchdog
        )
        # 启动截图必须先于"填数据"完成：首帧布局在慢机器上要 ~0.5s，
        # 所以给 _smoke_fill 留足间隔（只改节奏，不改任何输出文本）。
        self.after(150, self._smoke_initial_shot)
        self.after(700, self._smoke_fill)
        self.after(1400, self._smoke_after_fill)

    def _smoke_cancel_watchdog(self) -> None:
        if self._smoke_watchdog_after is not None:
            try:
                self.after_cancel(self._smoke_watchdog_after)
            except (tk.TclError, ValueError):
                pass
            self._smoke_watchdog_after = None

    def _smoke_watchdog(self) -> None:
        self._smoke_watchdog_after = None
        wizard = self.pack_tab.wizard
        step = getattr(wizard, "step", -1) if wizard is not None else -1
        print(f"[smoke] WATCHDOG TIMEOUT at step={step}")
        self._smoke_fail("看门狗超时：流程 20 秒内没有结束（疑似界面卡死）")
        self._smoke_abort()

    def _smoke_abort(self) -> None:
        if self._smoke_aborted:
            return
        self._smoke_aborted = True
        print("[smoke] SMOKE FAILED")
        try:
            self.pack_tab.close_wizard()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.pack_tab.shutdown()
        except Exception:  # noqa: BLE001
            pass
        for path in self._smoke_temp_dirs:
            shutil.rmtree(path, ignore_errors=True)
        self._smoke_temp_dirs = []
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _smoke_fail(self, message: str) -> None:
        self._smoke_ok = False
        self._smoke_errors.append(message)
        print(f"[smoke] 失败：{message}")

    def _smoke_folder(self) -> str:
        sample = Path(self.samples_dir) / "minimal-src"
        if sample.is_dir():
            return str(sample)
        # samples 被挪走时兜底：造一个最小目录，只要能跑通 UI 流程即可
        tmp = Path(tempfile.mkdtemp(prefix="cardstudio-smoke-"))
        self._smoke_temp_dirs.append(str(tmp))
        (tmp / "live2d").mkdir(parents=True, exist_ok=True)
        (tmp / "vits").mkdir(parents=True, exist_ok=True)
        (tmp / "vits" / "meta.json").write_text('{"sample_rate": 22050}', encoding="utf-8")
        (tmp / "vits" / "text2dur.ms").write_bytes(b"0" * 1024)
        (tmp / "vits" / "mel2wav.ms").write_bytes(b"0" * 1024)
        (tmp / "live2d" / "mock.model3.json").write_text(
            '{"Version": 3, "FileReferences": {}}', encoding="utf-8"
        )
        (tmp / "persona.txt").write_text("测试人格", encoding="utf-8")
        return str(tmp)

    def _smoke_cancel_folder(self) -> str:
        """取消测试专用素材目录。

        真 core 打 5 KB 的 samples 只要几十毫秒，150 ms 后请求取消时早就打完了
        —— 那不是取消逻辑的锅，是夹具太小。这里复制一份 minimal-src 再塞进
        8 个 8 MB 的大文件，让打包持续足够久、取消回调能生效；**故意不用几百个
        小文件**：那会给校验器制造几百条 I4001，界面要渲染几百行 issue，反而把
        「取消路径」测成「渲染压力测试」，把界面卡死。
        """
        source = Path(self._smoke_folder())
        root = Path(tempfile.mkdtemp(prefix="cardstudio-cancel-src-"))
        self._smoke_temp_dirs.append(str(root))
        card = root / "card"
        shutil.copytree(source, card)
        bulk = card / "live2d" / "textures" / "_bulk"
        bulk.mkdir(parents=True, exist_ok=True)
        payload = os.urandom(8 * 1024 * 1024)
        for index in range(8):
            (bulk / f"bulk_{index:02d}.bin").write_bytes(payload)
        print(
            f"[smoke] 取消测试素材：{card}（追加 8 个 8 MB 文件，"
            f"约 {8 * 8:.0f} MB）"
        )
        return str(card)

    def _smoke_initial_shot(self) -> None:
        """启动态截图：此时还没选文件夹，校验面板显示最小素材清单的目录树引导。

        必须 update() 一次让首帧真正画出来（只 update_idletasks 的话输入框等
        子窗口还没上色，截到的会是边框色块）。为了不让"填数据"的定时器抢在
        截图之前触发，它的延时留得比首帧布局宽裕（见 start_smoke）。
        """
        try:
            self.update_idletasks()
            self.update()
            self._smoke_take_shot("startup")
        except tk.TclError as exc:
            self._smoke_fail(f"启动态截图异常：{exc!r}")

    def _smoke_fill(self) -> None:
        try:
            # mock 的 pack 自带步进延迟，用小素材就够测取消；真 core 需要够长的
            # 打包时间才可能被取消，所以用带大文件批次的临时目录。
            if self._smoke_cancel and not self.is_mock:
                folder = self._smoke_cancel_folder()
            else:
                folder = self._smoke_folder()
            workdir = _HERE / "_smoke"
            workdir.mkdir(parents=True, exist_ok=True)

            if self._smoke_v3:
                pmx = Path(r"F:\MMD\模型\人物\可露凯Q版\Clukay.pmx")
                if not pmx.is_file():
                    print(
                        f"[smoke] 跳过 v3 场景：未找到 {pmx}"
                        "（缺少 F:\\MMD 素材，不判失败）"
                    )
                    self._smoke_v3 = False
                    self._smoke_v3_skipped = True
                else:
                    base = Path(folder)
                    voice_dir = (
                        str(base / "vits") if (base / "vits").is_dir() else None
                    )
                    out_path = workdir / "smoke-v3-out.lcard"
                    self.pack_tab.apply_smoke_data(
                        kind="model3d",
                        model3d=str(pmx),
                        voice_dir=voice_dir,
                        out_path=str(out_path),
                        card_id="clukay",
                        name="Clukay Q版",
                        subtitle="少女前线 · Q版 · MMD PMX 3D",
                        author="CardStudio",
                        view="bust",
                    )
                    lcard = Path(self.samples_dir) / "minimal.lcard"
                    if lcard.is_file():
                        self.inspect_tab.load_path(str(lcard))
                    self.update_idletasks()
                    print(
                        "[smoke] 窗口已建立："
                        f"backend={'MOCK' if self.is_mock else 'core.api'}，"
                        f"标题={self.title()!r}，"
                        f"窗口={self.winfo_width()}x{self.winfo_height()}，"
                        f"DPI 缩放={theme.SCALE:.2f}，字体={theme.FAMILY}"
                    )
                    print(
                        f"[smoke] 已填数据：素材文件夹={pmx}，ID=clukay，名字=Clukay Q版，"
                        f"输出={out_path}"
                    )
                    print(
                        "[smoke] 向导素材：外观=3D 模型 "
                        f"{pmx}，语音={voice_dir or '（无）'}"
                    )
                    self._smoke_open_wizard_and_log()
                    return

            out_path = workdir / "smoke-out.lcard"
            if self._smoke_cancel:
                # 上一次打包残留会干扰"取消后是否留下半成品"的判断，先清掉。
                try:
                    out_path.unlink()
                except FileNotFoundError:
                    pass

            # 向导第 1/2 步是两个独立来源：整根素材目录拆成 live2d/ 与 vits/
            # 分别在第 1、2 步选中，专门走一遍「组装临时目录」的路径。
            voice_dir = None
            base = Path(folder)
            if (base / "live2d").is_dir() and (base / "vits").is_dir():
                voice_dir = str(base / "vits")
                folder = str(base / "live2d")

            self.pack_tab.apply_smoke_data(
                folder=folder, voice_dir=voice_dir, out_path=str(out_path)
            )
            lcard = Path(self.samples_dir) / "minimal.lcard"
            if lcard.is_file():
                self.inspect_tab.load_path(str(lcard))
            self.update_idletasks()
            print(
                "[smoke] 窗口已建立："
                f"backend={'MOCK' if self.is_mock else 'core.api'}，"
                f"标题={self.title()!r}，"
                f"窗口={self.winfo_width()}x{self.winfo_height()}，"
                f"DPI 缩放={theme.SCALE:.2f}，字体={theme.FAMILY}"
            )
            print(
                f"[smoke] 已填数据：素材文件夹={folder}，ID=minimal，名字=最小测试卡，"
                f"输出={out_path}"
            )
            print(
                "[smoke] 向导素材：外观="
                f"{folder}，语音={voice_dir or '（第 1 步目录自带 vits/）'}"
            )
            self._smoke_open_wizard_and_log()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._smoke_fail(f"填充数据异常：{exc!r}")

    def _smoke_open_wizard_and_log(self) -> None:
        """打开二级向导：第 1 步已经预填好，直接显示识别结果。"""
        self.pack_tab.open_wizard()
        wizard = self.pack_tab.wizard
        if wizard is None:
            self._smoke_fail("打包向导没有打开")
            return
        print(
            "[smoke] 向导已打开："
            f"第 {wizard.step} / 5 步，标题={wizard.title()!r}"
        )
        try:
            wizard.update_idletasks()
            gx, gy = wizard.winfo_x(), wizard.winfo_y()
            gw, gh = wizard.winfo_width(), wizard.winfo_height()
            sw, sh = wizard.winfo_screenwidth(), wizard.winfo_screenheight()
            inside = gx >= 0 and gy >= 0 and gx + gw <= sw and gy + gh <= sh
        except tk.TclError:
            gx = gy = gw = gh = sw = sh = 0
            inside = False
        print(
            f"[smoke] 向导几何：pos=({gx},{gy}) size={gw}x{gh}，"
            f"屏幕={sw}x{sh}，在屏内={inside}"
        )

    def _smoke_counts_text(self, view) -> str:
        counts = view.counts()
        report = view.report() or {}
        return (
            f"错误 {counts['error']} / 警告 {counts['warning']} / 提示 {counts['info']}，"
            f"parsable={report.get('parsable')}, ok={report.get('ok')}, "
            f"importable={report.get('importable')}"
        )

    def _smoke_print_main_state(self) -> None:
        """向导走到第 4 步（素材已组装并校验）后打印旧的几行主窗口状态。"""
        print("[smoke] 打包页：" + self._smoke_counts_text(self.pack_tab.issues))
        print("[smoke] 打包页结论：" + self.pack_tab.issues.verdict_text())
        print(f"[smoke] 打包按钮：{self.pack_tab.pack_btn.cget('text')!r}，"
              f"state={self.pack_tab.pack_btn.state()}")
        print("[smoke] 体检页：" + self._smoke_counts_text(self.inspect_tab.issues))
        print("[smoke] 体检页结论：" + self.inspect_tab.issues.verdict_text())

    def _smoke_step_report(self, step: int) -> None:
        wizard = self.pack_tab.wizard
        if wizard is None:
            return
        state = wizard.smoke_state()
        print(
            f"[smoke] 向导：第 {step} / 5 步（{state['title']}），"
            f"下一步 {state['next_text']!r}，state={state['next_state']}，"
            f"上一步 state={state['prev_state']}"
        )

    def _smoke_after_fill(self) -> None:
        """向导驱动：1 → 2 → 3 → 4（等组装+校验）→ 打印主窗口状态 → 5 打包。"""
        if self._smoke_aborted:
            return
        if self.inspect_tab.is_busy:
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_after_fill)
                return
            self._smoke_fail("等待体检完成超时")
            self._smoke_finish()
            return
        wizard = self.pack_tab.wizard
        if wizard is None:
            self._smoke_fail("打包向导没有打开")
            self._smoke_finish()
            return
        if self.pack_tab.is_busy:
            # 第 4 步的组装/校验在后台跑，等它出结果再继续。
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_after_fill)
                return
            self._smoke_fail("等待素材组装/校验完成超时")
            self._smoke_finish()
            return

        step = wizard.step
        if step in (1, 2, 3):
            self._smoke_step_report(step)
            self._smoke_wizard_shot(f"wizard-step{step}")
            ok, reason = wizard.smoke_try_next()
            if not ok:
                self._smoke_fail(f"向导第 {step} 步不能继续：{reason}")
                self._smoke_finish()
                return
            self.after(80, self._smoke_after_fill)
            return

        if step == 4:
            if not self._smoke_reported:
                self._smoke_print_main_state()
                self._smoke_reported = True
            self._smoke_wizard_shot("wizard-step4")
            self._smoke_step_report(4)
            if not self._smoke_do_pack:
                self._smoke_close_wizard()
                self.after(150, self._smoke_capture_main)
                return
            ok, reason = wizard.smoke_try_next()
            if not ok:
                self._smoke_fail("向导第 4 步不能继续：" + reason)
                self._smoke_finish()
                return
            self.after(80, self._smoke_after_fill)
            return

        if step == 5:
            if not self._smoke_reported:
                self._smoke_print_main_state()
                self._smoke_reported = True
            if not self._smoke_started:
                self._smoke_wizard_shot("wizard-step5")
                self._smoke_step_report(5)
                print("[smoke] 触发打包流程（需要 clean 情景或可导入素材）…")
                ok, reason = wizard.smoke_try_next()
                if not ok:
                    self._smoke_fail("向导第 5 步不能开始打包：" + reason)
                    self._smoke_finish()
                    return
                self._smoke_started = True
                if self._smoke_cancel:
                    self.after(150, self._smoke_request_cancel)
                else:
                    # 打包中截一张：证明子线程打包时主线程仍在刷新进度条。
                    self.after(100, self._smoke_pack_progress_shot)
                self.after(200, self._smoke_wait_pack)
                return
            self.after(120, self._smoke_after_fill)
            return

        # 结果页已经出现（正常不会走到这里）
        self.after(120, self._smoke_after_fill)

    def _smoke_pack_progress_shot(self) -> None:
        try:
            if not self.pack_tab.is_busy:
                print("[smoke] 打包结束太快，没截到进行中的进度")
                return
            wizard = self.pack_tab.wizard
            if wizard is not None:
                wizard.update_idletasks()
                wizard.update()
            print(
                "[smoke] 打包中："
                + str(self.pack_tab.progress_info.cget("text"))
                + "；取消按钮 state="
                + str(self.pack_tab.cancel_btn.state())
            )
            if wizard is not None:
                self._smoke_shot_window(wizard, "packing")
            else:
                self._smoke_take_shot("packing")
        except tk.TclError as exc:
            self._smoke_fail(f"打包中截图异常：{exc!r}")

    def _smoke_request_cancel(self) -> None:
        try:
            print("[smoke] 请求取消打包（验证 cancel 回调路径）…")
            self.pack_tab._cancel_pack()
        except Exception as exc:  # noqa: BLE001
            self._smoke_fail(f"取消打包异常：{exc!r}")

    def _smoke_report_cancel(self) -> None:
        info = str(self.pack_tab.progress_info.cget("text"))
        out_path = self.pack_tab.out_var.get().strip()
        exists = Path(out_path).exists() if out_path else False
        print(f"[smoke] 取消结果：progress_info={info!r}，产物存在={exists}")
        if self.pack_tab._pack_result is not None:
            self._smoke_fail("取消请求太晚，打包已经完成")
        if "已取消" not in info:
            self._smoke_fail("取消后进度信息没有变成「已取消」")
        if exists:
            self._smoke_fail("取消后仍留下了不完整的产物文件")
        if self._smoke_ok:
            print("[smoke] 取消路径验证通过")

    def _smoke_shot_window(self, window, suffix: str = "") -> str:
        """抓指定窗口的截图；suffix 非空时命名为 xxx-suffix.png。"""
        base = Path(self._smoke_screenshot)
        path = str(base if not suffix else base.with_name(f"{base.stem}-{suffix}{base.suffix}"))
        try:
            base.parent.mkdir(parents=True, exist_ok=True)
            ok, message = capture_window_png(window.winfo_id(), path)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"异常：{exc!r}"
        exists = Path(path).is_file()
        size = Path(path).stat().st_size if exists else 0
        print(f"[smoke] 截图：{path}（ok={ok}，{message}，存在={exists}，字节={size}）")
        if not ok:
            self._smoke_fail("截图失败：" + message)
        return path

    def _smoke_take_shot(self, suffix: str = "") -> str:
        """抓一张主窗口截图；suffix 非空时命名为 xxx-suffix.png。"""
        return self._smoke_shot_window(self, suffix)

    def _smoke_wizard_shot(self, suffix: str) -> str:
        wizard = self.pack_tab.wizard
        if wizard is None:
            return ""
        try:
            wizard.update_idletasks()
            wizard.update()
        except tk.TclError:
            pass
        return self._smoke_shot_window(wizard, suffix)

    def _smoke_close_wizard(self) -> None:
        wizard = self.pack_tab.wizard
        if wizard is not None:
            try:
                wizard.close(force=True)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            self.update_idletasks()
        except tk.TclError:
            pass

    def _smoke_capture_main(self) -> None:
        """截主界面 + 展开第一条建议后的界面，证明 hint 不是直接堆在列表里。"""
        if self._smoke_aborted:
            return
        self._smoke_close_wizard()
        try:
            self.notebook.select(self.pack_tab)
            self.update_idletasks()
            self.update()
            self._smoke_take_shot("")
            if self.pack_tab.issues.expand_first_hint():
                self.update_idletasks()
                self.update()
                self._smoke_take_shot("hint")
            else:
                print("[smoke] 提示：当前打包页没有可展开的 hint")
        except tk.TclError as exc:
            self._smoke_fail(f"截图阶段 UI 异常：{exc!r}")
        self.after(120, self._smoke_legacy)

    def _smoke_legacy(self) -> None:
        """加载 v1 无语音卡，验证「可解析但不可导入」的双轨文案。"""
        legacy = Path(self.samples_dir) / "legacy-v1-no-voice.lcard"
        if not legacy.is_file():
            self._smoke_finish()
            return
        try:
            self.notebook.select(self.inspect_tab)
            self.inspect_tab.load_path(str(legacy))
        except tk.TclError as exc:
            self._smoke_fail(f"加载旧卡异常：{exc!r}")
        self.after(200, self._smoke_after_legacy)

    def _smoke_after_legacy(self) -> None:
        if self.inspect_tab.is_busy:
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_after_legacy)
                return
            self._smoke_fail("等待旧卡体检超时")
            self._smoke_finish()
            return
        print("[smoke] 旧卡（v1 无语音）：" + self._smoke_counts_text(self.inspect_tab.issues))
        print("[smoke] 旧卡结论：" + self.inspect_tab.issues.verdict_text())
        self.update_idletasks()
        self.update()
        self._smoke_take_shot("legacy")
        self.after(120, self._smoke_guide)

    def _smoke_guide(self) -> None:
        """截「最小素材清单」对话框，证明目录树确实搬进了界面。"""
        try:
            self.show_guide_dialog()
            dialog = getattr(self, "_guide_dialog", None)
            if dialog is None:
                self._smoke_fail("帮助对话框没有创建")
                self.after(120, self._smoke_after_guide)
                return
            dialog.update_idletasks()
            dialog.update()
            base = Path(self._smoke_screenshot)
            path = base.with_name(f"{base.stem}-guide{base.suffix}")
            base.parent.mkdir(parents=True, exist_ok=True)
            ok, message = capture_window_png(dialog.winfo_id(), str(path))
            exists = path.is_file()
            size = path.stat().st_size if exists else 0
            print(f"[smoke] 截图：{path}（ok={ok}，{message}，存在={exists}，字节={size}）")
            if not ok:
                self._smoke_fail("帮助对话框截图失败：" + message)
            dialog.destroy()
        except Exception as exc:  # noqa: BLE001
            self._smoke_fail(f"帮助对话框异常：{exc!r}")
        self.after(120, self._smoke_after_guide)

    def _smoke_after_guide(self) -> None:
        """v3 场景：常规流程走完后，先跑 v2.2 语言用例，再跑 Live2D 模型匹配冒烟。"""
        if self._smoke_language_requested and not self._smoke_language_done:
            self.after(120, self._smoke_v3_language_start)
            return
        if self._smoke_v3 and not self._smoke_match_done:
            self.after(120, self._smoke_v3_match_start)
        else:
            self.after(120, self._smoke_finish)

    # ---- v2.2 语言用例（--smoke-v3） -----------------------------------

    def _smoke_v3_language_start(self) -> None:
        """语言不一致用例：日语语音 + 中文人设/台词 → v3 校验应报 E8101 并禁用下一步。

        素材只写 %TEMP% 下的临时目录（结束统一清理），不往 _cards 写任何文件；
        顺手用中文测试卡做一次正样本 validate（存在才做）。
        """
        self._smoke_language_done = True
        if self.is_mock:
            print("[smoke] 跳过 v2.2 语言用例：MOCK 后端不产出语言校验（加 --real 运行）")
            self.after(0, self._smoke_after_language)
            return
        self._smoke_v3_zh_sample()
        sample = Path(self.samples_dir) / "minimal-src"
        if not sample.is_dir():
            print(f"[smoke] 跳过 v2.2 语言用例：未找到 {sample}")
            self.after(0, self._smoke_after_language)
            return
        try:
            root = Path(tempfile.mkdtemp(prefix="cardstudio-lang-src-"))
            self._smoke_temp_dirs.append(str(root))
            card = root / "card"
            shutil.copytree(sample, card)
            # 语音保持 minimal-src 的日语 symbols；只把人设与台词换成中文。
            (card / "persona.txt").write_text(
                "这是一个语言不一致的测试角色。\n", encoding="utf-8"
            )
            lines = {
                "model": "lang_mismatch",
                "sample_rate": 22050,
                "lines": [{"key": "hello", "text": "你好，这是一句中文台词。"}],
            }
            (card / "lines.json").write_text(
                json.dumps(lines, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self.pack_tab.apply_smoke_data(
                kind="voice",
                voice_dir=str(card / "vits"),
                out_path=str(root / "lang-mismatch-out.lcard"),
                card_id="lang_mismatch",
                name="语言不一致用例",
                subtitle="v2.2 语言用例（临时素材）",
                author="CardStudio",
            )
            print(
                "[smoke] v2.2 语言用例素材：语音="
                f"{card / 'vits'}（ja），人设/台词=中文（临时目录 {root}）"
            )
            self.pack_tab.open_wizard()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._smoke_fail(f"v2.2 语言用例：准备素材异常：{exc!r}")
            self.after(0, self._smoke_after_language)
            return
        if self.pack_tab.wizard is None:
            self._smoke_fail("v2.2 语言用例：打包向导没有打开")
            self.after(0, self._smoke_after_language)
            return
        self.after(120, self._smoke_v3_language_drive)

    def _smoke_v3_zh_sample(self) -> None:
        """中文测试卡（voice/persona/lines 全 zh）做正样本 validate，存在才做。"""
        lcard = Path(r"E:\liveTTS\_cards\zh_voice_test_v3.lcard")
        if not lcard.is_file():
            return
        try:
            report = self.backend.validate(str(lcard), mode="lcard")
        except Exception as exc:  # noqa: BLE001
            self._smoke_fail(f"v2.2 中文测试卡：validate 异常：{exc!r}")
            return
        language = report.get("language") if isinstance(report, dict) else None
        if not isinstance(language, dict):
            self._smoke_fail("v2.2 中文测试卡：报告没有 language 段")
            return
        print(
            "[smoke] v2.2 中文测试卡：语言："
            f"voice={language.get('voice')} persona={language.get('persona')} "
            f"lines={language.get('lines')} consistent={language.get('consistent')}"
        )
        if (
            language.get("voice") != "zh"
            or language.get("persona") != "zh"
            or language.get("lines") != "zh"
            or language.get("consistent") is not True
            or report.get("ok") is not True
        ):
            self._smoke_fail(f"v2.2 中文测试卡：语言判定或校验结果不符合预期（{language!r}）")

    def _smoke_v3_language_drive(self) -> None:
        if self._smoke_aborted:
            return
        wizard = self.pack_tab.wizard
        if wizard is None:
            self._smoke_fail("v2.2 语言用例：打包向导没有打开")
            self.after(0, self._smoke_after_language)
            return
        if self.pack_tab.is_busy:
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_v3_language_drive)
                return
            self._smoke_fail("v2.2 语言用例：等待素材校验完成超时")
            self._smoke_close_wizard()
            self.after(0, self._smoke_after_language)
            return
        step = wizard.step
        if step in (1, 2, 3):
            ok, reason = wizard.smoke_try_next()
            if not ok:
                self._smoke_fail(f"v2.2 语言用例：向导第 {step} 步不能继续：{reason}")
                self._smoke_close_wizard()
                self.after(0, self._smoke_after_language)
                return
            self.after(80, self._smoke_v3_language_drive)
            return
        if step != 4:
            self._smoke_fail(f"v2.2 语言用例：应停在第 4 步，实际 step={step}")
            self._smoke_close_wizard()
            self.after(0, self._smoke_after_language)
            return

        report = self.pack_tab.dir_report
        report = report if isinstance(report, dict) else {}
        language = report.get("language")
        language = language if isinstance(language, dict) else {}
        codes = [
            str(item.get("code") or "")
            for item in (report.get("issues") or [])
            if isinstance(item, dict)
        ]
        state = wizard.smoke_state()
        next_state = tuple(state.get("next_state") or ())
        voice = language.get("voice")
        persona = language.get("persona")
        lines = language.get("lines")
        consistent = language.get("consistent")
        has_e8101 = "E8101" in codes
        print(
            f"[smoke] v2.2 语言用例：{'E8101' if has_e8101 else '未报 E8101'} "
            f"voice={voice} persona={persona}，下一步 state={next_state}"
        )
        line_text = wizard.smoke_language_text()
        print(f"[smoke] v2.2 语言页语言行：{line_text or '（无）'}")
        if not has_e8101:
            self._smoke_fail("v2.2 语言用例：校验没有报 E8101")
        if voice != "ja" or persona != "zh" or lines != "zh" or consistent is not False:
            self._smoke_fail(f"v2.2 语言用例：语言判定不符合预期（{language!r}）")
        if next_state != ("disabled",):
            self._smoke_fail(f"v2.2 语言用例：第 4 步下一步没有禁用（state={next_state}）")
        if "语言不一致" not in line_text:
            self._smoke_fail(f"v2.2 语言用例：第 4 步没有显示语言不一致（{line_text!r}）")
        elif "voice=ja" not in line_text or "人设=zh" not in line_text:
            self._smoke_fail(f"v2.2 语言用例：语言行内容不完整（{line_text!r}）")
        try:
            advanced, _reason = wizard.smoke_try_next()
            if advanced:
                self._smoke_fail("v2.2 语言用例：第 4 步没有被拦住")
        except tk.TclError as exc:
            self._smoke_fail(f"v2.2 语言用例：检查第 4 步门禁异常：{exc!r}")
        self._smoke_wizard_shot("language")
        self._smoke_close_wizard()
        self.after(150, self._smoke_after_language)

    def _smoke_after_language(self) -> None:
        if self._smoke_aborted:
            return
        if self._smoke_v3 and not self._smoke_match_done:
            self.after(120, self._smoke_v3_match_start)
        else:
            self.after(120, self._smoke_finish)

    def _smoke_v3_match_start(self) -> None:
        """v3 匹配场景：用 E:\\liveTTS\\_cards 作模型库，卡 id hk416 应命中 hk416_src。"""
        library = Path(r"E:\liveTTS\_cards")
        live2d_dir = library / "hk416_src" / "live2d"
        if not library.is_dir() or not live2d_dir.is_dir():
            print(
                f"[smoke] 跳过 v3 匹配场景：未找到模型库 {library} 或 hk416_src\\live2d"
            )
            self._smoke_match_done = True
            self.after(0, self._smoke_finish)
            return
        base = Path(self._smoke_folder())
        voice_dir = str(base / "vits") if (base / "vits").is_dir() else None
        out_path = _HERE / "_smoke" / "smoke-v3-match-out.lcard"
        try:
            out_path.unlink()
        except FileNotFoundError:
            pass
        self.pack_tab.apply_smoke_data(
            kind="live2d",
            folder=str(live2d_dir),
            library_dir=str(library),
            voice_dir=voice_dir,
            out_path=str(out_path),
            card_id="hk416",
            name="HK416",
            subtitle="v3 匹配冒烟",
            author="CardStudio",
            view="bust",
        )
        print(
            f"[smoke] v3 匹配场景：卡 id=hk416，模型库={library}，"
            f"外观={live2d_dir}"
        )
        self.pack_tab.open_wizard()
        wizard = self.pack_tab.wizard
        if wizard is None:
            self._smoke_fail("v3 匹配场景：打包向导没有打开")
            self._smoke_match_done = True
            self.after(0, self._smoke_finish)
            return
        self.after(120, self._smoke_v3_match_drive)

    def _smoke_v3_match_drive(self) -> None:
        if self._smoke_aborted:
            return
        wizard = self.pack_tab.wizard
        if wizard is None:
            self._smoke_fail("v3 匹配场景：打包向导没有打开")
            self._smoke_match_done = True
            self._smoke_finish()
            return
        if self.pack_tab.is_busy:
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_v3_match_drive)
                return
            self._smoke_fail("v3 匹配场景：等待素材校验 / 匹配完成超时")
            self._smoke_match_done = True
            self._smoke_finish()
            return
        step = wizard.step
        if step in (1, 2, 3):
            ok, reason = wizard.smoke_try_next()
            if not ok:
                self._smoke_fail(f"v3 匹配场景：向导第 {step} 步不能继续：{reason}")
                self._smoke_match_done = True
                self._smoke_finish()
                return
            self.after(80, self._smoke_v3_match_drive)
            return
        if step == 4:
            candidates = self.pack_tab.match_candidates()
            ids = [str(item.get("modelId") or "") for item in candidates]
            selected = self.pack_tab.match_selected
            status = wizard.smoke_open_binding()
            lines = ", ".join(
                f"{item.get('modelId')} score={item.get('score')} "
                f"confidence={item.get('confidence')} "
                f"basis={','.join(item.get('basis') or [])}"
                for item in candidates
            )
            print("[smoke] v3 匹配候选：" + (lines or "（无）"))
            print(f"[smoke] v3 匹配选中：{selected or '（无）'}；绑定状态={status}")
            self._smoke_wizard_shot("binding")
            if "hk416_src" not in ids:
                self._smoke_fail("v3 匹配场景：卡 id hk416 没有命中 hk416_src")
            if selected != "hk416_src":
                self._smoke_fail("v3 匹配场景：没有选中 hk416_src")
            ok, reason = wizard.smoke_try_next()
            if not ok:
                self._smoke_fail("v3 匹配场景：向导第 4 步不能继续：" + reason)
                self._smoke_match_done = True
                self._smoke_finish()
                return
            self.after(80, self._smoke_v3_match_drive)
            return
        if step == 5:
            if not self._smoke_match_packing:
                self._smoke_match_packing = True
                print("[smoke] v3 匹配场景：开始打包（验证 bindings.json 写入）…")
                ok, reason = wizard.smoke_try_next()
                if not ok:
                    self._smoke_fail("v3 匹配场景：不能开始打包：" + reason)
                    self._smoke_match_done = True
                    self._smoke_finish()
                    return
                self.after(200, self._smoke_v3_match_wait)
                return
            self.after(120, self._smoke_v3_match_drive)
            return
        self.after(120, self._smoke_v3_match_drive)

    def _smoke_v3_match_wait(self) -> None:
        if self._smoke_aborted:
            return
        wizard = self.pack_tab.wizard
        if self.pack_tab.is_busy or (wizard is not None and not wizard.result_shown):
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_v3_match_wait)
                return
            self._smoke_fail("v3 匹配场景：等待打包完成超时")
            self._smoke_match_done = True
            self._smoke_finish()
            return
        result = self.pack_tab._pack_result or {}
        artifact = self.pack_tab._artifact_report
        if not isinstance(result, dict) or not result.get("ok"):
            self._smoke_fail("v3 匹配场景：打包没有成功完成")
        else:
            print(
                "[smoke] v3 匹配场景打包："
                f"out={result.get('out_path')}，bytes={result.get('bytes')}，"
                f"entries={result.get('entries')}"
            )
        bindings_error = self.pack_tab.bindings_error
        out_path = str(result.get("out_path") or self.pack_tab.out_var.get().strip())
        bindings_file = Path(out_path).parent / "bindings.json"
        if bindings_error:
            self._smoke_fail("v3 匹配场景：写 bindings.json 失败：" + bindings_error)
        elif not bindings_file.is_file():
            self._smoke_fail("v3 匹配场景：产物同目录没有生成 bindings.json")
        else:
            entry = {}
            try:
                doc = json.loads(bindings_file.read_text(encoding="utf-8-sig"))
                entry = (doc.get("bindings") or {}).get("hk416") or {}
            except Exception as exc:  # noqa: BLE001
                self._smoke_fail(f"v3 匹配场景：bindings.json 无法解析：{exc!r}")
            print(
                f"[smoke] v3 绑定：{bindings_file}（hk416 → "
                f"{entry.get('modelId')}，confidence={entry.get('confidence')}，"
                f"source={entry.get('source')}）"
            )
            if entry.get("modelId") != "hk416_src":
                self._smoke_fail("v3 匹配场景：bindings.json 没有绑定 hk416_src")
            expected = self.pack_tab.bindings_path
            if expected and os.path.normcase(expected) != os.path.normcase(str(bindings_file)):
                self._smoke_fail("v3 匹配场景：结果页记录的绑定文件路径不对")
        if isinstance(artifact, dict):
            print(
                "[smoke] v3 匹配场景产物复校："
                + self._smoke_counts_text(self.pack_tab.issues)
            )
        if wizard is not None:
            print(
                "[smoke] v3 匹配场景结果页："
                + ("已显示" if wizard.result_shown else "未显示")
            )
            try:
                wizard.smoke_open_result_details()
                wizard.update_idletasks()
            except tk.TclError:
                pass
            self._smoke_wizard_shot("match-result")
            self._smoke_close_wizard()
        self._smoke_match_done = True
        self.after(150, self._smoke_finish)

    def _smoke_wait_pack(self) -> None:
        if self._smoke_aborted:
            return
        wizard = self.pack_tab.wizard
        result_ready = bool(
            self._smoke_cancel or wizard is None or getattr(wizard, "result_shown", False)
        )
        if self.pack_tab.is_busy or not result_ready:
            if time.monotonic() < self._smoke_deadline:
                self.after(150, self._smoke_wait_pack)
                return
            self._smoke_fail("等待打包完成超时")
            self._smoke_finish()
            return

        if self._smoke_cancel:
            self._smoke_report_cancel()
            self._smoke_close_wizard()
            self.after(150, self._smoke_capture_main)
            return

        result = self.pack_tab._pack_result
        artifact = self.pack_tab._artifact_report
        if not isinstance(result, dict) or not result.get("ok"):
            self._smoke_fail("打包没有成功完成")
        else:
            print(
                "[smoke] 打包结果："
                f"out={result.get('out_path')}，bytes={result.get('bytes')}，"
                f"entries={result.get('entries')}"
            )
            if self._smoke_v3:
                version = result.get("manifest_version")
                report_json = result.get("report_json")
                has_report = isinstance(report_json, dict)
                print(
                    f"[smoke] v3 产物：manifest_version={version}，"
                    f"report.json={'有' if has_report else '无'}"
                )
                if version != 3:
                    self._smoke_fail("v3 场景没有产出 v3 卡（manifest_version != 3）")
                if not has_report:
                    self._smoke_fail("v3 卡没有 report_json")
                else:
                    counts = report_json.get("counts") or {}
                    textures = report_json.get("textures") or {}
                    coverage = report_json.get("coverage") or {}
                    print(
                        "[smoke] v3 模型概况："
                        f"顶点={counts.get('vertices')}，三角面={counts.get('triangles')}，"
                        f"材质={counts.get('materials')}，骨骼={counts.get('bones')}，"
                        f"表情={counts.get('morphs')}"
                    )
                    print(
                        "[smoke] v3 报告摘要："
                        f"bytesDecoded={textures.get('bytesDecoded')}，"
                        f"coverage.keyBones={coverage.get('keyBones')}，"
                        f"blink={coverage.get('blink')}，mouth={coverage.get('mouth')}"
                    )
        if not isinstance(artifact, dict):
            self._smoke_fail("打包后没有拿到产物复校报告")
        else:
            print("[smoke] 产物复校：" + self._smoke_counts_text(self.pack_tab.issues))
            print("[smoke] 产物复校结论：" + self.pack_tab.issues.verdict_text())
        print(f"[smoke] 进度信息：{self.pack_tab.progress_info.cget('text')}")
        if wizard is not None:
            print(
                "[smoke] 向导结果页："
                + ("已显示（✓ 打包成功）" if wizard.result_shown else "未显示")
            )
            self._smoke_wizard_shot("wizard-result")
            if self._smoke_v3:
                try:
                    wizard.smoke_open_result_details()
                    wizard.update_idletasks()
                except tk.TclError:
                    pass
                self._smoke_wizard_shot("wizard-result-details")
            self._smoke_close_wizard()
        self.after(150, self._smoke_after_close)

    def _smoke_after_close(self) -> None:
        """关掉向导后确认主窗口「体检」页已经刷成新产物。"""
        if self.inspect_tab.is_busy:
            if time.monotonic() < self._smoke_deadline:
                self.after(120, self._smoke_after_close)
                return
            self._smoke_fail("等待体检页刷新超时")
            self._smoke_finish()
            return
        print("[smoke] 向导关闭后体检页：" + self._smoke_counts_text(self.inspect_tab.issues))
        print("[smoke] 向导关闭后结论：" + self.inspect_tab.issues.verdict_text())
        self.after(150, self._smoke_capture_main)

    def _smoke_finish(self) -> None:
        if self._smoke_aborted:
            return
        self._smoke_cancel_watchdog()
        try:
            self.update_idletasks()
            self.update()
        except tk.TclError:
            pass
        print("[smoke] " + ("SMOKE OK" if self._smoke_ok else "SMOKE FAILED"))
        self.after(250, self._smoke_quit)

    def _smoke_quit(self) -> None:
        self._smoke_cancel_watchdog()
        for path in self._smoke_temp_dirs:
            shutil.rmtree(path, ignore_errors=True)
        self._smoke_temp_dirs = []
        try:
            self.pack_tab.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


def tkfont_families(root: tk.Misc) -> list[str]:
    import tkinter.font as tkfont

    return list(tkfont.families(root))


class GuideDialog(tk.Toplevel):
    """「最小素材清单」对话框：目录树 + 准备要点 + 打包器自动完成的事。"""

    def __init__(self, parent: tk.Misc, *, title: str, text: str):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.BG)
        self.transient(parent)
        width = min(int(900 * theme.SCALE), int(self.winfo_screenwidth() * 0.9))
        height = min(int(660 * theme.SCALE), int(self.winfo_screenheight() * 0.85))
        self.geometry(f"{width}x{height}")
        self.minsize(int(600 * theme.SCALE), int(400 * theme.SCALE))

        card = widgets.RoundedCard(self, surface=theme.BG, pad=(16, 14))
        card.pack(fill="both", expand=True, padx=theme.px(14), pady=theme.px(14))
        card.body.grid_rowconfigure(0, weight=1)
        card.body.grid_columnconfigure(0, weight=1)

        text_widget = tk.Text(
            card.body,
            wrap="none",
            bd=0,
            highlightthickness=0,
            bg=theme.PANEL_2,
            fg=theme.TEXT_SUB,
            insertbackground=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            font=theme.MONO,
            padx=theme.px(12),
            pady=theme.px(10),
        )
        text_widget.grid(row=0, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(card.body, orient="vertical", command=text_widget.yview)
        yscroll.grid(row=0, column=1, sticky="ns", padx=(theme.px(6), 0))
        xscroll = ttk.Scrollbar(card.body, orient="horizontal", command=text_widget.xview)
        xscroll.grid(row=1, column=0, sticky="ew", pady=(theme.px(6), 0))
        text_widget.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        text_widget.insert("1.0", text)
        text_widget.configure(state="disabled")

        footer = tk.Frame(card.body, bg=theme.PANEL)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(theme.px(12), 0))
        GhostButton(footer, text="关闭", command=self.destroy).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())
        self._center(parent)
        self.bind("<Map>", lambda _e: widgets.apply_dark_titlebar(self), add="+")

    def _center(self, parent: tk.Misc) -> None:
        self.update_idletasks()
        width = self.winfo_width() or int(900 * theme.SCALE)
        height = self.winfo_height() or int(660 * theme.SCALE)
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = y = 80
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CardStudio —— 把素材文件夹打包成 .lcard（Windows 桌面界面）"
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="无人值守冒烟：建立真实窗口、填入示例数据、截图后退出（退出码 0）",
    )
    parser.add_argument(
        "--smoke-pack",
        action="store_true",
        help="冒烟时额外走一次完整打包流程（建议同时指定 --scenario clean）",
    )
    parser.add_argument(
        "--smoke-cancel",
        action="store_true",
        help="冒烟时走一次「打包中途取消」流程（隐含 --smoke --smoke-pack，建议配 --scenario clean）",
    )
    parser.add_argument(
        "--smoke-v3",
        action="store_true",
        help=(
            "冒烟时走 v3 场景：3D 模型（Clukay.pmx）检查 + 打包，v2.2 语言不一致用例"
            "（E8101，临时素材），并用 E:\\liveTTS\\_cards 验证 Live2D 匹配"
            "（素材缺失时跳过，不判失败）"
        ),
    )
    parser.add_argument(
        "--scenario",
        choices=("demo", "clean"),
        default="",
        help="MOCK 演示情景：demo=1错误2警告1提示；clean=0错误（可打包）",
    )
    parser.add_argument(
        "--screenshot",
        default="",
        help="冒烟时窗口截图输出路径（PNG）；默认写 gui/_smoke/cardstudio-smoke.png",
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="强制使用真实核心引擎（不可用时直接失败，不回落 MOCK）",
    )
    parser.add_argument("--version", action="version", version=f"CardStudio GUI {VERSION}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # 冒烟默认强制 MOCK：结果确定、不依赖 core-engine 的进度；
    # 要测真数据时加 --smoke --real。
    smoke_requested = bool(
        args.smoke or args.smoke_pack or args.smoke_cancel or args.smoke_v3
    )
    force_mock = smoke_requested and not args.real
    try:
        backend, is_mock, note = load_backend(
            force_mock=force_mock, allow_fallback=not args.real
        )
    except Exception as exc:  # noqa: BLE001
        print(f"无法加载核心引擎：{exc}")
        return 3

    if is_mock:
        # 打包类冒烟必须用 clean 情景（demo 情景故意带 1 个错误，按钮会被禁用）。
        scenario = args.scenario
        if not scenario and (args.smoke_pack or args.smoke_cancel or args.smoke_v3):
            scenario = "clean"
        if scenario:
            setter = getattr(backend, "set_scenario", None)
            if callable(setter):
                setter(scenario)
                note += f"；情景={scenario}"

    dpi = make_dpi_aware()
    try:
        app = CardStudioApp(backend, is_mock, note, dpi=dpi, smoke=smoke_requested)
    except tk.TclError as exc:
        print(f"无法创建窗口（没有可用的桌面会话？）：{exc}")
        return 2
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 2

    if smoke_requested:
        app.start_smoke(
            screenshot=args.screenshot,
            do_pack=args.smoke_pack or args.smoke_cancel or args.smoke_v3,
            cancel=args.smoke_cancel,
            v3=args.smoke_v3,
        )
    try:
        app.mainloop()
    except KeyboardInterrupt:
        try:
            app.destroy()
        except tk.TclError:
            pass
        return 0
    finally:
        try:
            app.destroy()
        except tk.TclError:
            pass

    if smoke_requested and not app.smoke_ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
