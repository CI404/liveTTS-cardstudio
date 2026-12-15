"""界面主题：深色配色、中文字体、DPI 缩放。

为什么集中管理：

* 需求要求中文不乱码，字体必须优先 Microsoft YaHei UI（回退 YaHei / SimHei）；
* 颜色与 App 图标同源（深 navy 底 + 白色线框 + 薄荷绿点缀），必须全局一致：
  错误红 / 警告琥珀 / 提示蓝在深色底上要提亮，配色散落在各页很容易写错；
* 高 DPI 下字号由 Tk 的 tk scaling 放大，但像素级间距不会自动放大，
  所以这里提供 px() 把 96dpi 下的设计像素换算成当前 DPI 的像素。

色板是唯一事实源：调用方只允许使用本模块里的名字，不要在页面里写色值。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

# 由 app.py 在创建 Tk 之后设置（需要在有 root 的情况下才能查字体家族）。
FAMILY = "Microsoft YaHei UI"
MONO_FAMILY = "Consolas"
SCALE = 1.0

_PREFERRED = ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "SimSun")


def pick_family(root: tk.Misc) -> str:
    """选出第一个可用的中文字体家族；都没有则保留 Tk 默认。"""
    try:
        families = set(tkfont.families(root))
    except tk.TclError:
        return "TkDefaultFont"
    for name in _PREFERRED:
        if name in families:
            return name
    return "TkDefaultFont"


def px(value: int | float) -> int:
    """把 96dpi 设计值换算成当前 DPI 的像素。"""
    return max(1, int(round(float(value) * (SCALE or 1.0))))


# ---------------------------------------------------------------------------
# 深色色板（与 tools/icon-src.png 同一套：深底 + 薄荷绿点缀）
# ---------------------------------------------------------------------------

BG = "#0E1016"          # 页面底
PANEL = "#161A22"       # 卡片
PANEL_2 = "#1B2029"     # 次级卡片 / hover
LINE = "#252A35"        # 分隔线、边框
ACCENT = "#5FD3A0"      # 主色（薄荷绿）
ACCENT_HI = "#74DFB0"   # 主色 hover（比常态略亮）
ACCENT_DK = "#3FA97C"   # 主色按下态
ON_ACCENT = "#0E1016"   # 主色上的文字
TEXT = "#EDEFF5"        # 主文字
TEXT_SUB = "#98A2B6"    # 次文字（深色底上 ≥ 5.5:1，正文/说明用）
TEXT_DIM = "#7E889B"    # 弱文字（原先 3.6:1 太糊，提到 ≈ 4.8:1）
ERROR = "#FF7A7A"       # 错误（深色底要提亮）
ERROR_BG = "#2A1518"
WARN = "#E8C26A"        # 警告
WARN_BG = "#2A2416"
INFO = "#7FB4FF"        # 提示
INFO_BG = "#161E2A"
OK = "#5FD3A0"


def _shade(color: str, peak: int = 0x2A) -> str:
    """把色板色按亮度压到深色底用的「同色调低亮背景」。

    用同一条公式可以从 ERROR / WARN 反推出色板里的 ERROR_BG / WARN_BG
    （#FF7A7A→#2A1414≈#2A1518，#E8C26A→#2A2313≈#2A2416），所以它不算新颜色：
    色板没给 OK_BG，但要求「绿字浅绿底」，这里用同一算法从 OK 推出 OK_BG。
    """
    color = color.lstrip("#")
    r, g, b = (int(color[i : i + 2], 16) for i in (0, 2, 4))
    scale = peak / float(max(r, g, b) or 1)
    return "#%02X%02X%02X" % (round(r * scale), round(g * scale), round(b * scale))


OK_BG = _shade(OK)      # 由 OK 推导的浅绿底（见 _shade 说明）

# ---------------------------------------------------------------------------
# 兼容旧名字（页面改造过程中可能还有引用；值全部映射到新色板）
# ---------------------------------------------------------------------------

CARD_BG = PANEL
PANEL_BG = PANEL_2
TEXT_MUTED = TEXT_SUB
BORDER = LINE
LINK = ACCENT

# ---------------------------------------------------------------------------
# 三个级别：错误=提亮红、警告=琥珀、提示=蓝（warning 不能是红色）
# ---------------------------------------------------------------------------

LEVEL_MARK = {"error": "✖", "warning": "▲", "info": "ⓘ"}
LEVEL_NAME = {"error": "错误", "warning": "警告", "info": "提示"}
LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}
LEVEL_FG = {"error": ERROR, "warning": WARN, "info": INFO}
LEVEL_ACCENT = {"error": ERROR, "warning": WARN, "info": INFO}   # issue 行左侧 3px 色条
LEVEL_BAR_BG = {"error": ERROR_BG, "warning": WARN_BG, "info": INFO_BG}
LEVEL_BADGE_BG = {"error": ERROR_BG, "warning": WARN_BG, "info": INFO_BG}
LEVEL_ROW_BG = {"error": PANEL, "warning": PANEL, "info": PANEL}  # 行底色统一，级别靠色条

# ---- 结论条 / 双轨 chip ----------------------------------------------------
OK_FG = OK
NO_FG = ERROR
NO_BG = ERROR_BG
NEUTRAL_FG = TEXT_SUB
NEUTRAL_BG = PANEL_2

# ---------------------------------------------------------------------------
# 字体（字号是点值：Tk 的 scaling 会按 DPI 放大，不要写死像素）
# ---------------------------------------------------------------------------

FONT_UI = FAMILY
H1: tuple = (FONT_UI, 15, "bold")
H2: tuple = (FONT_UI, 11, "bold")
H3: tuple = (FONT_UI, 10, "bold")
BODY: tuple = (FONT_UI, 10)
SMALL: tuple = (FONT_UI, 9)
MONO: tuple = (MONO_FAMILY, 9)


def use_family(family: str, mono_family: str | None = None) -> None:
    """app.py 选好字体后调用，刷新所有字体常量（含等宽字体）。"""
    global FAMILY, MONO_FAMILY, FONT_UI, H1, H2, H3, BODY, SMALL, MONO
    FAMILY = family or FAMILY
    if mono_family:
        MONO_FAMILY = mono_family
    FONT_UI = FAMILY
    H1 = (FAMILY, 15, "bold")
    H2 = (FAMILY, 11, "bold")
    H3 = (FAMILY, 10, "bold")
    BODY = (FAMILY, 10)
    SMALL = (FAMILY, 9)
    MONO = (MONO_FAMILY, 9)


def ui_font(size: int = 10, *, bold: bool = False, family: str | None = None) -> tuple:
    return ((family or FAMILY), size, "bold") if bold else ((family or FAMILY), size)


def mono_font(size: int = 9) -> tuple:
    return (MONO_FAMILY, size)


def apply_named_fonts(root: tk.Misc, family: str) -> None:
    """把 Tk 的所有命名默认字体统一切成中文字体。

    ttk 控件的文字基本都来自这些命名字体，改完以后按钮/标签/输入框不会
    再出现中文挤在一起或方块乱码。
    """
    size = 10
    for name in (
        "TkDefaultFont",
        "TkTextFont",
        "TkFixedFont",
        "TkMenuFont",
        "TkHeadingFont",
        "TkCaptionFont",
        "TkSmallCaptionFont",
        "TkIconFont",
        "TkTooltipFont",
    ):
        try:
            font = tkfont.nametofont(name)
            font.configure(family=family, size=size)
        except tk.TclError:
            continue


def init_ttk(root: tk.Misc) -> None:
    """把仍在使用 ttk 的那几个控件（滚动条、菜单）也染成深色。

    ttk 的主题（vista）是系统画的，深色底下会出现白槽和浅灰渐变；
    换成 clam 后才能逐项指定颜色。真正的按钮/页签/进度条已经全部自绘，
    这里只负责滚动条这类「不值得自绘」的部件。
    """
    from tkinter import ttk

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:  # pragma: no cover - 极老的 Tk
        pass

    style.configure(
        ".",
        background=BG,
        foreground=TEXT,
        fieldbackground=PANEL_2,
        bordercolor=LINE,
        darkcolor=PANEL,
        lightcolor=PANEL_2,
        troughcolor=PANEL,
        focuscolor=ACCENT,
        selectbackground=ACCENT_DK,
        selectforeground=ON_ACCENT,
        font=BODY,
    )
    for orient in ("Vertical", "Horizontal"):
        name = f"{orient}.TScrollbar"
        style.configure(
            name,
            background=PANEL_2,
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=TEXT_DIM,
            lightcolor=PANEL_2,
            darkcolor=PANEL_2,
            relief="flat",
            arrowsize=px(12),
            width=px(10),
        )
        style.map(
            name,
            background=[("active", LINE), ("disabled", PANEL)],
            arrowcolor=[("active", TEXT_SUB), ("disabled", LINE)],
        )
    # 兜底：万一还有漏网的 ttk 控件，也不要在深色底上变白。
    style.configure("TButton", background=PANEL_2, foreground=TEXT, bordercolor=LINE)
    style.map("TButton", background=[("active", LINE)], foreground=[("disabled", TEXT_DIM)])
    style.configure("TLabel", background=PANEL, foreground=TEXT)
    style.configure("TFrame", background=PANEL)


__all__ = [
    "BG",
    "PANEL",
    "PANEL_2",
    "LINE",
    "ACCENT",
    "ACCENT_HI",
    "ACCENT_DK",
    "ON_ACCENT",
    "TEXT",
    "TEXT_SUB",
    "TEXT_DIM",
    "ERROR",
    "ERROR_BG",
    "WARN",
    "WARN_BG",
    "INFO",
    "INFO_BG",
    "OK",
    "OK_BG",
    "CARD_BG",
    "PANEL_BG",
    "TEXT_MUTED",
    "BORDER",
    "LINK",
    "LEVEL_MARK",
    "LEVEL_NAME",
    "LEVEL_ORDER",
    "LEVEL_FG",
    "LEVEL_ACCENT",
    "LEVEL_BAR_BG",
    "LEVEL_BADGE_BG",
    "LEVEL_ROW_BG",
    "OK_FG",
    "NO_FG",
    "NO_BG",
    "NEUTRAL_FG",
    "NEUTRAL_BG",
    "FONT_UI",
    "H1",
    "H2",
    "H3",
    "BODY",
    "SMALL",
    "MONO",
    "pick_family",
    "px",
    "ui_font",
    "mono_font",
    "use_family",
    "apply_named_fonts",
    "init_ttk",
]
