"""深色主题的自制控件（纯 tkinter Canvas / Frame，只用标准库）。

为什么自己做：

* ttk 在深色主题下几乎不可控（方角、浅灰渐变、固定边框色），套用 vista 主题
  在深色底上会留下「2005 年的灰盒子」，所以主视觉控件全部自绘；
* tkinter 没有圆角矩形原生支持，用 Canvas 的 ``create_polygon(smooth=True)``
  画圆角足够干净，不需要 PIL 之类的第三方包；
* 自绘控件必须能被既有代码当 ttk 控件用（``state(['disabled'])``、
  ``cget('text')``、``configure(text=...)``、``invoke()``、``state()``），
  这样打包页逻辑与 ``--smoke`` 的日志契约（按钮文字 / state）都不用改。

约定：所有尺寸走 ``theme.px()``（高 DPI 下同步放大），颜色只来自 theme 色板。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

try:  # 允许 gui.app 以脚本或包两种方式导入
    from . import theme
except ImportError:  # pragma: no cover - 兜底：直接跑本文件时
    import theme  # type: ignore[no-redef]


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    """圆角矩形的顶点序列（配合 Canvas 的 ``smooth=True`` 使用）。

    Tk 没有原生圆角，这组「角上重复取点」的多边形是社区通用的做法：
    重复点让 spline 在角上收成圆弧，直边保持笔直。r 自动夹到半宽/半高，
    这样 pill 形状（r = h/2）也能直接用同一个函数。
    """
    r = max(0.0, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    return [
        x1 + r, y1,
        x1 + r, y1,
        x2 - r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1 + r,
        x1, y1,
    ]


_FONTS: dict[str, tkfont.Font] = {}


def font_of(widget: tk.Misc, spec) -> tkfont.Font:
    """把字体元组转成可 measure 的 Font 对象（带缓存，避免每次重建）。

    缓存按「字体描述」建键；如果同一个进程里先后建过多个 Tk 根窗口
    （冒烟/测试里常见），旧 Font 属于已销毁的解释器，这里探测到就重建。
    """
    key = "|".join(str(part) for part in spec)
    cached = _FONTS.get(key)
    if cached is not None:
        try:
            cached.measure("x")
            return cached
        except tk.TclError:
            _FONTS.pop(key, None)
    try:
        cached = tkfont.Font(root=widget.winfo_toplevel(), font=spec)
    except tk.TclError:
        cached = tkfont.Font(root=widget.winfo_toplevel(), font=(theme.FAMILY, 10))
    _FONTS[key] = cached
    return cached


def fit_text(font: tkfont.Font, text: str, max_width: int) -> str:
    """把文字压到 ``max_width`` 内：超长就截断并补 ``…``。

    Canvas 控件按实际宽度绘制，容器被压窄时文字必须跟着收，否则会画出
    Canvas 边界被裁掉（用户看到的「圆角缺一角 / 文字被切」）。
    """
    text = str(text)
    try:
        max_width = int(max_width)
    except (TypeError, ValueError):
        return text
    if max_width <= 0:
        return ""
    try:
        if font.measure(text) <= max_width:
            return text
        ellipsis = "…"
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid] + ellipsis) <= max_width:
                low = mid
            else:
                high = mid - 1
        return (text[:low] + ellipsis) if low else ellipsis
    except tk.TclError:
        return text


def surface_of(widget: tk.Misc) -> str:
    """取父控件底色，让自绘控件的圆角外圈和卡片底色一致（不留灰角）。"""
    try:
        bg = widget.cget("bg")
        if bg:
            return str(bg)
    except (tk.TclError, AttributeError):
        pass
    try:
        return str(widget.cget("background"))
    except (tk.TclError, AttributeError):
        return theme.BG


def apply_dark_titlebar(window: tk.Misc) -> None:
    """让 Windows 标题栏也变深色（Win10 1809+ 的 DWMWA_USE_IMMERSIVE_DARK_MODE）。

    深色客户区配白色标题栏会显得界面「断了」；老系统 / 非 Windows 上失败无所谓。
    注意：PrintWindow 截图抓不到 DWM 深色标题栏（会画成系统默认样式），
    但真实桌面上标题栏是深色的。
    """
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetAncestor(window.winfo_id(), 2) or window.winfo_id()
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
        )
    except Exception:  # noqa: BLE001 - 纯装饰，失败不影响功能
        pass


def set_enabled(widget, enabled: bool) -> None:
    """统一的启停入口：自绘控件用 set_enabled，ttk 用 state，tk 用 configure。"""
    for name in ("set_enabled",):
        setter = getattr(widget, name, None)
        if callable(setter):
            setter(bool(enabled))
            return
    from tkinter import ttk  # 局部导入，避免模块级依赖

    try:
        if isinstance(widget, ttk.Widget):
            widget.state(["!disabled"] if enabled else ["disabled"])
            return
    except tk.TclError:
        return
    try:
        widget.configure(state="normal" if enabled else "disabled")
    except tk.TclError:
        pass


def card_title(master, text: str, sub: str = "", *, surface: str = theme.PANEL) -> tk.Frame:
    """卡片小标题：主标题 + 右侧灰色说明（例如「写进 manifest.json」）。"""
    row = tk.Frame(master, bg=surface)
    tk.Label(
        row, text=text, bg=surface, fg=theme.TEXT, font=theme.H2, anchor="w"
    ).pack(side="left")
    if sub:
        tk.Label(
            row, text=sub, bg=surface, fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w"
        ).pack(side="left", padx=(theme.px(8), 0), pady=(theme.px(2), 0))
    return row


# ---------------------------------------------------------------------------
# 圆角卡片
# ---------------------------------------------------------------------------


class RoundedCard(tk.Frame):
    """圆角卡片：Canvas 画圆角矩形当背景，内容放进 ``self.body``。

    用法::

        card = RoundedCard(parent)
        card.grid(row=0, column=0, sticky="ew")
        tk.Label(card.body, text="素材文件夹").grid(...)

    ``self.body`` 用 grid 参与布局，所以卡片高度由内容决定；背景 Canvas 用
    place 铺满整块（不参与尺寸计算），尺寸变化时重绘圆角。
    """

    def __init__(
        self,
        master,
        *,
        surface: str | None = None,
        fill: str = theme.PANEL,
        border: str = theme.LINE,
        radius: int | None = None,
        pad: tuple[int, int] = (16, 14),
    ):
        self._surface = surface or surface_of(master)
        super().__init__(master, bg=self._surface)
        self._fill = fill
        self._border = border
        self._radius = theme.px(radius if radius is not None else 12)
        self._pad = (theme.px(pad[0]), theme.px(pad[1]))
        self._after_id: str | None = None
        self._drawn = False

        self._canvas = tk.Canvas(
            self, bg=self._surface, highlightthickness=0, bd=0, takefocus=0
        )
        self._canvas.place(x=0, y=0, relwidth=1.0, relheight=1.0)

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.grid(
            row=0, column=0, sticky="nsew", padx=self._pad[0], pady=self._pad[1]
        )

        self.bind("<Configure>", self._on_configure)
        # 去抖的 after 回调必须随卡片一起取消，否则卡片先被销毁时会留下
        # Tcl 的 "invalid command name" 噪音。
        self.bind("<Destroy>", self._on_destroy, add="+")
        # 首帧立即画：--smoke 的截图可能在 150ms 后就抓，不能等去抖。
        self._draw()

    # -- 绘制 ----------------------------------------------------------

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except (tk.TclError, ValueError):
                pass
            self._after_id = None

    def _on_configure(self, _event=None) -> None:
        if not self._drawn:
            self._draw()
            return
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except (tk.TclError, ValueError):
                pass
        self._after_id = self.after(30, self._draw)

    def _draw(self) -> None:
        self._after_id = None
        try:
            width = self.winfo_width()
            height = self.winfo_height()
        except tk.TclError:
            return
        if width <= 4 or height <= 4:
            return
        self._canvas.delete("all")
        self._canvas.create_polygon(
            rounded_rect_points(0.5, 0.5, width - 0.5, height - 0.5, self._radius),
            smooth=True,
            fill=self._fill,
            outline=self._border,
            width=1,
        )
        self._drawn = True

    def set_border(self, color: str) -> None:
        """按状态换边框色（例如整卡进入错误态）。"""
        if color == self._border:
            return
        self._border = color
        self._draw()


# ---------------------------------------------------------------------------
# 按钮
# ---------------------------------------------------------------------------


class _CanvasButton(tk.Canvas):
    """圆角实心 / 描边按钮的公共实现（hover / pressed / disabled 三态）。"""

    _tone = "ghost"

    def __init__(
        self,
        master,
        text: str = "",
        command=None,
        *,
        font=None,
        height: int | None = None,
        padx: int | None = None,
        radius: int | None = None,
        surface: str | None = None,
        enabled: bool = True,
    ):
        self._surface = surface or surface_of(master)
        self._height = theme.px(height if height is not None else 34)
        super().__init__(
            master,
            bg=self._surface,
            highlightthickness=0,
            bd=0,
            height=self._height,
            width=theme.px(24),
            takefocus=0,
        )
        self._text = str(text)
        self._command = command
        self._font = font or theme.SMALL
        self._padx = theme.px(padx if padx is not None else 14)
        self._radius = theme.px(radius if radius is not None else 9)
        self._enabled = bool(enabled)
        self._hover = False
        self._pressed = False
        self._sync_width()
        self._sync_cursor()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    # -- 绘制 ----------------------------------------------------------

    def _palette(self) -> tuple[str, str, str]:
        """返回 (填充色, 文字色, 描边色)；颜色只取 theme 色板里的值。"""
        if not self._enabled:
            if self._tone == "accent":
                # 禁用态：LINE 底 + TEXT_DIM 字（不用半透明，深色下半透明更糊）
                return theme.LINE, theme.TEXT_DIM, theme.LINE
            return theme.PANEL, theme.TEXT_DIM, theme.LINE
        if self._tone == "accent":
            if self._pressed:
                fill = theme.ACCENT_DK
            elif self._hover:
                fill = theme.ACCENT_HI
            else:
                fill = theme.ACCENT
            return fill, theme.ON_ACCENT, fill
        if self._tone == "danger":
            fill = theme.ERROR_BG if not self._hover else theme.ERROR_BG
            return fill, theme.ERROR, theme.ERROR if self._hover else theme.LINE
        # ghost：描边 + 透明感（实心用卡片底色，hover 换 PANEL_2）
        if self._pressed:
            return theme.LINE, theme.TEXT, theme.LINE
        if self._hover:
            return theme.PANEL_2, theme.TEXT, theme.LINE
        return theme.PANEL, theme.TEXT_SUB, theme.LINE

    def _redraw(self) -> None:
        try:
            width = self.winfo_width()
            height = self.winfo_height()
            if width <= 1:
                width = self.winfo_reqwidth()
            if height <= 1:
                height = self.winfo_reqheight()
        except tk.TclError:
            return
        self.delete("all")
        if width <= 2 or height <= 2:
            return
        fill, fg, border = self._palette()
        # smooth=True 的样条在圆角处会外溢 1~2px（150% DPI 同比放大），
        # Canvas 会硬裁自己的边界 → 圆角两端像被削平。向内缩 inset，给外溢留余量。
        inset = float(theme.px(2))
        if width <= 2 * inset + 2 or height <= 2 * inset + 2:
            inset = 1.0
        radius = min(self._radius, max(1.0, (height - 2 * inset) / 2.0))
        self.create_polygon(
            rounded_rect_points(
                inset, inset, width - inset, height - inset, radius
            ),
            smooth=True,
            fill=fill,
            outline=border,
            width=1,
        )
        dy = 1 if (self._pressed and self._enabled) else 0
        text = fit_text(font_of(self, self._font), self._text, width - 2 * theme.px(4))
        self.create_text(
            width / 2.0, height / 2.0 + dy, text=text, fill=fg, font=self._font
        )

    def _sync_width(self) -> None:
        # + 2*inset：绘制时向内缩了，宽度必须补回来，否则文字会贴边。
        inset = theme.px(2)
        width = font_of(self, self._font).measure(self._text) + 2 * self._padx + 2 * inset
        self.configure(width=max(theme.px(40), width))

    def _sync_cursor(self) -> None:
        try:
            self.configure(cursor="hand2" if self._enabled else "arrow")
        except tk.TclError:
            pass

    # -- 事件 ----------------------------------------------------------

    def _on_enter(self, _event=None) -> None:
        if not self._enabled:
            return
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _event=None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, _event=None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and self._enabled:
            self.invoke()

    # -- ttk 兼容接口 ---------------------------------------------------

    def invoke(self):
        if self._enabled and callable(self._command):
            return self._command()
        return None

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._hover = False
        self._pressed = False
        self._sync_cursor()
        self._redraw()

    def state(self, spec=None):
        """仿 ttk：``state()`` 返回状态元组，``state(['disabled'])`` 切换。"""
        if spec is None:
            return () if self._enabled else ("disabled",)
        flags = list(spec) if isinstance(spec, (list, tuple, set)) else [spec]
        for flag in flags:
            if flag == "disabled":
                self.set_enabled(False)
            elif flag == "!disabled":
                self.set_enabled(True)
        return self.state()

    def configure(self, cnf=None, **kw):  # noqa: D401 - tkinter 约定同名
        text = kw.pop("text", None)
        state = kw.pop("state", None)
        font = kw.pop("font", None)
        command = kw.pop("command", None)
        if command is not None:
            self._command = command
        if font is not None:
            self._font = font
        if text is not None:
            self._text = str(text)
            self._sync_width()
            self._redraw()
        if state is not None:
            self.set_enabled(state not in ("disabled", False))
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        return None

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return "disabled" if not self._enabled else "normal"
        return super().cget(key)

    def __setitem__(self, key, value):
        self.configure(**{key: value})


class PrimaryButton(_CanvasButton):
    """主操作按钮：ACCENT 实心圆角、加粗、默认高 38（设计像素）。"""

    _tone = "accent"

    def __init__(self, master, text: str = "", command=None, **kw):
        kw.setdefault("font", theme.H2)
        kw.setdefault("height", 38)
        kw.setdefault("padx", 20)
        super().__init__(master, text=text, command=command, **kw)


class GhostButton(_CanvasButton):
    """次要操作：描边幽灵按钮（深底 + 1px LINE 边框）。"""

    _tone = "ghost"

    def __init__(self, master, text: str = "", command=None, **kw):
        kw.setdefault("font", theme.BODY)
        kw.setdefault("height", 32)
        kw.setdefault("padx", 14)
        super().__init__(master, text=text, command=command, **kw)


class LinkButton(tk.Label):
    """低权重文字按钮：无底色无边框，hover 才亮成主色。

    用于「或选择文件夹…」「重新识别」「取消」这类次要动作：不和主按钮抢注意力，
    但仍然是可点击的（与普通说明文字用颜色/光标区分）。接口兼容
    ``configure(text=..., command=...)`` / ``invoke()`` / ``cget('text')``。
    """

    def __init__(
        self,
        master,
        text: str = "",
        command=None,
        *,
        font=None,
        fg: str | None = None,
        hover_fg: str | None = None,
        surface: str | None = None,
    ):
        self._surface = surface or surface_of(master)
        self._base_fg = fg or theme.TEXT_SUB
        self._hover_fg = hover_fg or theme.ACCENT
        self._command = command
        self._enabled = True
        self._hovering = False
        super().__init__(
            master,
            text=str(text),
            bg=self._surface,
            fg=self._base_fg,
            font=font or theme.BODY,
            cursor="hand2" if callable(command) else "arrow",
            anchor="w",
            takefocus=0,
        )
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    # -- 事件 -----------------------------------------------------------

    def _on_click(self, _event=None):
        return self.invoke()

    def _on_enter(self, _event=None) -> None:
        self._hovering = True
        if self._enabled:
            try:
                super().configure(fg=self._hover_fg)
            except tk.TclError:
                pass

    def _on_leave(self, _event=None) -> None:
        self._hovering = False
        try:
            super().configure(fg=self._base_fg)
        except tk.TclError:
            pass

    # -- 接口 -----------------------------------------------------------

    def invoke(self):
        if self._enabled and callable(self._command):
            return self._command()
        return None

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        try:
            super().configure(
                fg=self._base_fg if self._enabled else theme.TEXT_DIM,
                cursor="hand2" if (self._enabled and callable(self._command)) else "arrow",
            )
        except tk.TclError:
            pass

    def state(self, spec=None):
        if spec is None:
            return () if self._enabled else ("disabled",)
        flags = list(spec) if isinstance(spec, (list, tuple, set)) else [spec]
        for flag in flags:
            if flag == "disabled":
                self.set_enabled(False)
            elif flag == "!disabled":
                self.set_enabled(True)
        return self.state()

    def configure(self, cnf=None, **kw):  # noqa: D401 - tkinter 约定同名
        command = kw.pop("command", None)
        if command is not None:
            self._command = command
            try:
                super().configure(cursor="hand2" if callable(command) else "arrow")
            except tk.TclError:
                pass
        fg = kw.pop("fg", None)
        if fg is None:
            fg = kw.pop("foreground", None)
        if fg is not None:
            self._base_fg = fg
            try:
                super().configure(fg=self._hover_fg if self._hovering else fg)
            except tk.TclError:
                pass
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)
        return None


# ---------------------------------------------------------------------------
# 徽标 / chip
# ---------------------------------------------------------------------------


class Pill(tk.Canvas):
    """圆角 chip / 徽标：可选前景色、背景色、描边，宽度随文字自适应。"""

    def __init__(
        self,
        master,
        text: str = "",
        *,
        fg: str | None = None,
        fill: str | None = None,
        border: str | None = None,
        font=None,
        padx: int | None = None,
        height: int | None = None,
        surface: str | None = None,
        command=None,
        hover_fg: str | None = None,
        hover_fill: str | None = None,
        hover_border: str | None = None,
    ):
        self._surface = surface or surface_of(master)
        self._height = theme.px(height if height is not None else 22)
        super().__init__(
            master,
            bg=self._surface,
            highlightthickness=0,
            bd=0,
            height=self._height,
            width=theme.px(16),
            takefocus=0,
        )
        self._text = str(text)
        self._fg = fg or theme.TEXT_SUB
        self._fill = fill or theme.PANEL_2
        self._border = border or theme.LINE
        self._font = font or theme.SMALL
        self._padx = theme.px(padx if padx is not None else 9)
        self._command = command
        self._hover_fg = hover_fg
        self._hover_fill = hover_fill
        self._hover_border = hover_border
        self._enabled = True
        self._hover = False
        self._sync_width()
        if callable(command):
            self.configure(cursor="hand2")
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<Button-1>", lambda _e: self._invoke())
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    # -- 绘制 ----------------------------------------------------------

    def _current(self) -> tuple[str, str, str]:
        if self._hover and callable(self._command) and self._enabled:
            return (
                self._hover_fg or self._fg,
                self._hover_fill or self._fill,
                self._hover_border or self._border,
            )
        if not self._enabled:
            return theme.TEXT_DIM, self._fill, self._border
        return self._fg, self._fill, self._border

    def _redraw(self) -> None:
        try:
            width = self.winfo_width()
            height = self.winfo_height()
            if width <= 1:
                width = self.winfo_reqwidth()
            if height <= 1:
                height = self.winfo_reqheight()
        except tk.TclError:
            return
        self.delete("all")
        if width <= 2 or height <= 2:
            return
        fg, fill, border = self._current()
        inset = float(theme.px(2))
        if width <= 2 * inset + 2 or height <= 2 * inset + 2:
            inset = 1.0
        radius = max(1.0, (height - 2 * inset) / 2.0)
        self.create_polygon(
            rounded_rect_points(
                inset, inset, width - inset, height - inset, radius
            ),
            smooth=True,
            fill=fill,
            outline=border,
            width=1,
        )
        text = fit_text(font_of(self, self._font), self._text, width - 2 * theme.px(3))
        self.create_text(width / 2.0, height / 2.0, text=text, fill=fg, font=self._font)

    def _sync_width(self) -> None:
        # 与 Pill 同理：绘制时向内缩 inset，宽度要补回来。
        inset = theme.px(2)
        width = font_of(self, self._font).measure(self._text) + 2 * self._padx + 2 * inset
        self.configure(width=max(theme.px(18), width))

    # -- 事件 / 接口 -----------------------------------------------------

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._redraw()

    def _invoke(self):
        if self._enabled and callable(self._command):
            return self._command()
        return None

    def invoke(self):
        return self._invoke()

    def set(
        self,
        *,
        text: str | None = None,
        fg: str | None = None,
        fill: str | None = None,
        border: str | None = None,
    ) -> None:
        if fg is not None:
            self._fg = fg
        if fill is not None:
            self._fill = fill
        if border is not None:
            self._border = border
        if text is not None and text != self._text:
            self._text = str(text)
            self._sync_width()
        self._redraw()

    def set_hover(
        self,
        *,
        fg: str | None = None,
        fill: str | None = None,
        border: str | None = None,
    ) -> None:
        """设定 hover 配色（Segment 里未选中项 hover 变亮字色就靠它）。"""
        self._hover_fg = fg
        self._hover_fill = fill
        self._hover_border = border
        self._redraw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._redraw()

    def configure(self, cnf=None, **kw):
        text = kw.pop("text", None)
        fg = kw.pop("fg", None) or kw.pop("foreground", None)
        fill = kw.pop("fill", None)
        border = kw.pop("border", None) or kw.pop("outline", None)
        if text is not None or fg is not None or fill is not None or border is not None:
            self.set(text=text, fg=fg, fill=fill, border=border)
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)

    def cget(self, key):
        if key == "text":
            return self._text
        return super().cget(key)


class ChipFlow(tk.Frame):
    """一行 chip 的自动换行容器（窗口变窄时 chip 落到第二行，不裁切）。"""

    def __init__(self, master, *, surface: str | None = None, gapx: int | None = None, gapy: int | None = None):
        self._surface = surface or surface_of(master)
        super().__init__(master, bg=self._surface, height=theme.px(24))
        self._gapx = theme.px(gapx if gapx is not None else 8)
        self._gapy = theme.px(gapy if gapy is not None else 6)
        self._pills: list[Pill] = []
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event=None) -> None:
        self._reflow(event.width if event is not None else self.winfo_width())

    def set_chips(self, chips) -> None:
        """chips: 字符串列表，或 {'text','fg','fill','border'} 字典列表。"""
        for child in self.winfo_children():
            child.destroy()
        self._pills = []
        for spec in chips or ():
            if isinstance(spec, str):
                spec = {"text": spec}
            pill = Pill(
                self,
                text=str(spec.get("text", "")),
                fg=spec.get("fg"),
                fill=spec.get("fill"),
                border=spec.get("border"),
                font=spec.get("font") or theme.SMALL,
                height=24,
                padx=10,
                surface=self._surface,
            )
            self._pills.append(pill)
        self._reflow(self.winfo_width())

    def _reflow(self, width: int) -> None:
        if not self._pills:
            try:
                self.configure(height=1)
            except tk.TclError:
                pass
            return
        width = int(width or 0)
        x = y = row_h = 0
        for pill in self._pills:
            w = pill.winfo_reqwidth()
            h = pill.winfo_reqheight()
            if x and width and x + w > width:
                x = 0
                y += row_h + self._gapy
                row_h = 0
            pill.place(x=x, y=y)
            x += w + self._gapx
            row_h = max(row_h, h)
        try:
            self.configure(height=max(1, y + row_h))
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# 可折叠区块
# ---------------------------------------------------------------------------


class Fold(tk.Frame):
    """可折叠区块：标题行（箭头 + 标题 + 右侧一行状态），点整行展开 / 收起。

    用于「可选操作」和「详情」：默认收起，收起时只占一行；状态文字始终显示在
    标题右侧（例如「已匹配 hk416_src（可信度高）」/「没有绑定」）。配色与字体
    全部走 ``theme``，不引入新的视觉语言。
    """

    def __init__(
        self,
        master,
        *,
        title: str,
        surface: str | None = None,
        body_surface: str | None = None,
        font=None,
        status_font=None,
    ):
        self._surface = surface or surface_of(master)
        self._body_surface = body_surface or self._surface
        super().__init__(master, bg=self._surface)
        self.grid_columnconfigure(0, weight=1)
        self._open = False
        self._font = font or theme.BODY
        self._header = tk.Frame(self, bg=self._surface, cursor="hand2")
        self._header.grid(row=0, column=0, sticky="ew")
        self._header.grid_columnconfigure(1, weight=1)
        self._arrow = tk.Label(
            self._header,
            text="▸",
            bg=self._surface,
            fg=theme.TEXT_SUB,
            font=self._font,
            cursor="hand2",
        )
        self._arrow.grid(row=0, column=0, sticky="w")
        self._title = tk.Label(
            self._header,
            text=str(title),
            bg=self._surface,
            fg=theme.TEXT_SUB,
            font=self._font,
            anchor="w",
            cursor="hand2",
        )
        self._title.grid(row=0, column=1, sticky="w", padx=(theme.px(6), 0))
        self._status = tk.Label(
            self._header,
            text="",
            bg=self._surface,
            fg=theme.TEXT_SUB,
            font=status_font or theme.SMALL,
            anchor="e",
            justify="right",
            cursor="hand2",
            wraplength=theme.px(380),
        )
        self._status.grid(row=0, column=2, sticky="e")
        self.body = tk.Frame(self, bg=self._body_surface)
        self.body.grid(row=1, column=0, sticky="ew")
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_remove()
        for widget in (self._header, self._arrow, self._title, self._status):
            widget.bind("<Button-1>", lambda _event: self.toggle())

    def is_open(self) -> bool:
        return bool(self._open)

    def set_open(self, opened: bool) -> None:
        self._open = bool(opened)
        try:
            self._arrow.configure(text="▾" if self._open else "▸")
            self._title.configure(fg=theme.TEXT if self._open else theme.TEXT_SUB)
            if self._open:
                self.body.grid()
            else:
                self.body.grid_remove()
        except tk.TclError:
            pass

    def toggle(self) -> bool:
        self.set_open(not self._open)
        return self._open

    def set_title(self, text: str) -> None:
        try:
            self._title.configure(text=str(text))
        except tk.TclError:
            pass

    def set_status(self, text: str, fg: str | None = None) -> None:
        try:
            self._status.configure(text=str(text), fg=fg or theme.TEXT_SUB)
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# 页签 / 分段选择
# ---------------------------------------------------------------------------


class SegmentedTabs(tk.Frame):
    """顶部两段式页签（替代 ttk.Notebook）。

    保持 ``add(widget, text=...)`` / ``select(widget)`` 的调用形状，
    这样 app.py 里既有的 ``notebook.select(self.pack_tab)`` 不用改。
    """

    def __init__(self, master, *, surface: str | None = None, panel: str | None = None):
        self._surface = surface or theme.BG
        self._panel = panel or theme.BG
        super().__init__(master, bg=self._surface)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._bar = tk.Frame(self, bg=self._panel)
        self._bar.grid(row=0, column=0, sticky="ew")
        self._rule = tk.Frame(self, bg=theme.LINE, height=max(1, theme.px(1)))
        self._rule.grid(row=0, column=0, sticky="sew")
        self._rule.lift()

        self.body = tk.Frame(self, bg=self._surface)
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(0, weight=1)

        self._tabs: list[dict] = []
        self._active: int | None = None

    def add(self, widget, text: str = "") -> None:
        item = tk.Frame(self._bar, bg=self._panel)
        item.pack(side="left", padx=(theme.px(14), 0))
        label = tk.Label(
            item,
            text=text,
            bg=self._panel,
            fg=theme.TEXT_SUB,
            font=theme.H2,
            padx=theme.px(6),
            pady=theme.px(6),
            cursor="hand2",
            anchor="w",
        )
        label.pack(side="top", fill="x")
        underline = tk.Frame(item, bg=self._panel, height=max(2, theme.px(2)))
        underline.pack(side="top", fill="x")

        index = len(self._tabs)
        label.bind("<Button-1>", lambda _e, i=index: self.select(i))
        label.bind("<Enter>", lambda _e, i=index: self._on_hover(i, True))
        label.bind("<Leave>", lambda _e, i=index: self._on_hover(i, False))
        self._tabs.append(
            {"widget": widget, "item": item, "label": label, "underline": underline}
        )
        widget.grid(row=0, column=0, sticky="nsew")
        if self._active is None:
            self.select(index)
        else:
            widget.grid_remove()

    def _on_hover(self, index: int, hovering: bool) -> None:
        if index == self._active:
            return
        label = self._tabs[index]["label"]
        try:
            label.configure(fg=theme.TEXT if hovering else theme.TEXT_SUB)
        except tk.TclError:
            pass

    def select(self, target=None):
        if target is None:
            return self._tabs[self._active]["widget"] if self._active is not None else None
        index = target if isinstance(target, int) else None
        if index is None:
            for i, tab in enumerate(self._tabs):
                if tab["widget"] is target:
                    index = i
                    break
        if index is None or not (0 <= index < len(self._tabs)):
            return None
        for i, tab in enumerate(self._tabs):
            try:
                if i == index:
                    tab["label"].configure(fg=theme.ACCENT)
                    tab["underline"].configure(bg=theme.ACCENT)
                    tab["widget"].grid()
                    tab["widget"].lift()
                else:
                    tab["label"].configure(fg=theme.TEXT_SUB)
                    tab["underline"].configure(bg=self._panel)
                    tab["widget"].grid_remove()
            except tk.TclError:
                continue
        self._active = index
        return self._tabs[index]["widget"]

    def tabs(self) -> list:
        return [tab["widget"] for tab in self._tabs]


class Segmented(tk.Frame):
    """三选一 pills（例：取景 auto / full / bust），绑定到 tk.StringVar。"""

    def __init__(
        self,
        master,
        variable: tk.StringVar,
        options,
        *,
        surface: str | None = None,
        font=None,
    ):
        self._surface = surface or surface_of(master)
        super().__init__(master, bg=self._surface)
        self._var = variable
        self._choices = list(options)
        self._font = font or theme.BODY
        self._enabled = True
        self._pills: dict[str, Pill] = {}
        for value, label in self._choices:
            pill = Pill(
                self,
                text=label,
                font=self._font,
                height=24,
                padx=12,
                surface=self._surface,
                command=lambda v=value: self._pick(v),
            )
            pill.pack(side="left", padx=(0, theme.px(8)))
            self._pills[value] = pill
        try:
            self._trace = variable.trace_add("write", self._on_var_changed)
        except tk.TclError:  # pragma: no cover
            self._trace = None
        self._sync()

    def _pick(self, value: str) -> None:
        if not self._enabled:
            return
        self._var.set(value)
        self._sync()

    def _on_var_changed(self, *_args) -> None:
        self._sync()

    def _sync(self) -> None:
        current = self._var.get()
        for value, pill in self._pills.items():
            if not self._enabled:
                pill.set_hover(fg=None, fill=None, border=None)
                pill.set(fg=theme.TEXT_DIM, fill=theme.PANEL_2, border=theme.LINE)
                continue
            if value == current:
                pill.set_hover(fg=theme.ON_ACCENT, fill=theme.ACCENT, border=theme.ACCENT)
                pill.set(fg=theme.ON_ACCENT, fill=theme.ACCENT, border=theme.ACCENT)
            else:
                pill.set_hover(fg=theme.TEXT, fill=theme.PANEL_2, border=theme.LINE)
                pill.set(fg=theme.TEXT_SUB, fill=theme.PANEL_2, border=theme.LINE)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._sync()

    def state(self, spec=None):
        if spec is None:
            return () if self._enabled else ("disabled",)
        flags = list(spec) if isinstance(spec, (list, tuple, set)) else [spec]
        for flag in flags:
            if flag == "disabled":
                self.set_enabled(False)
            elif flag == "!disabled":
                self.set_enabled(True)
        return self.state()


# ---------------------------------------------------------------------------
# 进度条
# ---------------------------------------------------------------------------


class SlimProgress(tk.Canvas):
    """自绘圆角进度条（ttk.Progressbar 在深色下是一条灰白槽，很难看）。"""

    def __init__(
        self,
        master,
        *,
        surface: str | None = None,
        height: int | None = None,
        value: float = 0,
        maximum: float = 100,
    ):
        self._surface = surface or surface_of(master)
        self._height = theme.px(height if height is not None else 10)
        super().__init__(
            master,
            bg=self._surface,
            highlightthickness=0,
            bd=0,
            height=self._height,
            width=theme.px(80),
            takefocus=0,
        )
        self._value = float(value or 0)
        self._maximum = float(maximum or 1) or 1.0
        self.bind("<Configure>", lambda _e: self._redraw())
        self._redraw()

    # -- 接口 -----------------------------------------------------------

    def set_progress(self, value: float, maximum: float | None = None) -> None:
        if maximum is not None:
            try:
                self._maximum = max(1.0, float(maximum))
            except (TypeError, ValueError):
                self._maximum = 1.0
        try:
            self._value = float(value)
        except (TypeError, ValueError):
            self._value = 0.0
        self._redraw()

    def configure(self, cnf=None, **kw):
        if "maximum" in kw or "value" in kw:
            self.set_progress(kw.pop("value", self._value), kw.pop("maximum", None))
        if cnf is not None:
            super().configure(cnf)
        if kw:
            super().configure(**kw)

    def cget(self, key):
        if key == "value":
            return self._value
        if key == "maximum":
            return self._maximum
        return super().cget(key)

    # -- 绘制 -----------------------------------------------------------

    def _redraw(self) -> None:
        try:
            width = self.winfo_width()
            height = self.winfo_height()
            if width <= 4:
                width = self.winfo_reqwidth()
            if height <= 4:
                height = self.winfo_reqheight()
        except tk.TclError:
            return
        self.delete("all")
        if width <= 4 or height <= 4:
            return
        inset = 1.0
        radius = max(1.0, height / 2.0 - inset)
        self.create_polygon(
            rounded_rect_points(inset, inset, width - inset, height - inset, radius),
            smooth=True,
            fill=theme.PANEL_2,
            outline="",
        )
        frac = 0.0 if self._maximum <= 0 else max(0.0, min(1.0, self._value / self._maximum))
        fill_w = min(width - inset, max(inset + 1.0, width * frac))
        if frac > 0.0 and fill_w >= 1.0:
            fill_w = max(fill_w, min(width - inset, inset + radius * 2.0))
            self.create_polygon(
                rounded_rect_points(inset, inset, fill_w, height - inset, radius),
                smooth=True,
                fill=theme.ACCENT,
                outline="",
            )


# ---------------------------------------------------------------------------
# 输入框
# ---------------------------------------------------------------------------


class DarkEntry(tk.Frame):
    """深色输入框：1px 描边 Frame 包一个 tk.Entry，聚焦描边变 ACCENT。

    ttk.Entry 的边框颜色是主题写死的（深色下会出现刺眼的白色立体边），
    而 tk.Entry 的 highlightcolor 也只能做一档；这里用「Frame 当边框 +
    内嵌 1px 留白」实现任意颜色的 1px 描边，并且不依赖任何主题。
    """

    def __init__(
        self,
        master,
        textvariable: tk.StringVar | None = None,
        *,
        font=None,
        surface: str | None = None,
        border: str | None = None,
    ):
        self._surface = surface or surface_of(master)
        self._border = border or theme.LINE
        super().__init__(master, bg=self._border)
        self.entry = tk.Entry(
            self,
            textvariable=textvariable,
            font=font or theme.BODY,
            bg=theme.PANEL_2,
            fg=theme.TEXT,
            disabledbackground=theme.PANEL_2,
            disabledforeground=theme.TEXT_DIM,
            readonlybackground=theme.PANEL_2,
            insertbackground=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            takefocus=1,
            width=1,
        )
        self.entry.pack(fill="both", expand=True, padx=1, pady=1, ipady=theme.px(4), ipadx=theme.px(8))
        self._normal_border = self._border
        self._invalid = False
        self.entry.bind("<FocusIn>", self._on_focus_in, add="+")
        self.entry.bind("<FocusOut>", self._on_focus_out, add="+")

    # -- 描边状态 -------------------------------------------------------

    def _apply_border(self, color: str) -> None:
        if color == self._border:
            return
        self._border = color
        try:
            self.configure(bg=color)
        except tk.TclError:
            pass

    def _on_focus_in(self, _event=None) -> None:
        self._apply_border(theme.ERROR if self._invalid else theme.ACCENT)

    def _on_focus_out(self, _event=None) -> None:
        self._apply_border(theme.ERROR if self._invalid else self._normal_border)

    def set_invalid(self, invalid: bool) -> None:
        """非法值：描边变 ERROR（未聚焦时也保持红色，方便一眼看出来）。"""
        self._invalid = bool(invalid)
        self._apply_border(
            theme.ERROR
            if self._invalid
            else (theme.ACCENT if self._focused() else self._normal_border)
        )

    def _focused(self) -> bool:
        try:
            return self.focus_get() is self.entry
        except (tk.TclError, KeyError):
            return False

    def set_enabled(self, enabled: bool) -> None:
        try:
            self.entry.configure(state="normal" if enabled else "disabled")
        except tk.TclError:
            pass
        if not enabled:
            self._apply_border(self._normal_border)

    def state(self, spec=None):
        if spec is None:
            enabled = str(self.entry.cget("state")) != "disabled"
            return () if enabled else ("disabled",)
        flags = list(spec) if isinstance(spec, (list, tuple, set)) else [spec]
        for flag in flags:
            if flag == "disabled":
                self.set_enabled(False)
            elif flag == "!disabled":
                self.set_enabled(True)
        return self.state()

    # -- 便利转发 -------------------------------------------------------

    def bind(self, sequence=None, func=None, add=None):  # noqa: D401 - 转发到内层 Entry
        return self.entry.bind(sequence, func, add)

    def focus_set(self):  # noqa: D401 - 转发到内层 Entry
        return self.entry.focus_set()

    def get(self) -> str:
        return self.entry.get()

    def select_range(self, start, end):
        self.entry.select_range(start, end)


# ---------------------------------------------------------------------------
# 深色模态对话框（替代系统 messagebox）
# ---------------------------------------------------------------------------


class MessageDialog(tk.Toplevel):
    """深色确认 / 提示框：替代浅色的 ``tkinter.messagebox``。

    用法::

        dialog = MessageDialog(parent, title=..., message=...)
        parent.wait_window(dialog)
        if dialog.result: ...

    为什么不用 messagebox：Windows 的 messagebox 由系统绘制（白标题栏 + 灰底），
    压在深色向导上既刺眼、又会在用户截图里被误认成"别的程序"。本类沿用
    RoundedCard + 主题色，并且严格处理全局 grab：打开时接管，关闭时还给原持有者。
    """

    def __init__(
        self,
        parent,
        *,
        title: str,
        message: str,
        yes_text: str = "确定",
        no_text: str = "取消",
        info_only: bool = False,
    ):
        super().__init__(parent)
        self.result = False
        self._closed = False
        self._prev_grab = None

        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        self.transient(parent)
        self.resizable(False, False)

        card = RoundedCard(self, surface=theme.BG, pad=(20, 16))
        card.pack(fill="both", expand=True, padx=theme.px(12), pady=theme.px(12))
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        tk.Label(
            body, text=title, bg=theme.PANEL, fg=theme.TEXT, font=theme.H2, anchor="w",
            justify="left",
        ).grid(row=0, column=0, sticky="ew")
        tk.Label(
            body, text=message, bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.BODY,
            anchor="w", justify="left", wraplength=theme.px(420),
        ).grid(row=1, column=0, sticky="ew", pady=(theme.px(8), 0))

        buttons = tk.Frame(body, bg=theme.PANEL)
        buttons.grid(row=2, column=0, sticky="ew", pady=(theme.px(16), 0))
        if info_only:
            PrimaryButton(
                buttons, text=yes_text, command=self._yes, height=34, padx=18
            ).pack(side="right")
        else:
            GhostButton(
                buttons, text=no_text, command=self._no, height=34, padx=16
            ).pack(side="right")
            PrimaryButton(
                buttons, text=yes_text, command=self._yes, height=34, padx=18
            ).pack(side="right", padx=(0, theme.px(8)))

        self.bind("<Escape>", lambda _e: self._no())
        self.bind("<Return>", lambda _e: self._yes())
        self.update_idletasks()
        self._center(parent)
        self._take_grab()
        try:
            self.deiconify()
            self.focus_set()
        except tk.TclError:
            pass
        self.bind("<Map>", lambda _e: apply_dark_titlebar(self), add="+")

    def _center(self, parent) -> None:
        width = max(self.winfo_reqwidth(), theme.px(360))
        height = self.winfo_reqheight()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        try:
            parent_w = parent.winfo_width()
            parent_h = parent.winfo_height()
            parent_x = parent.winfo_rootx()
            parent_y = parent.winfo_rooty()
        except tk.TclError:
            parent_w = parent_h = 0
            parent_x = parent_y = 0
        if parent_w > theme.px(80) and parent_h > theme.px(60):
            x = parent_x + max(0, (parent_w - width) // 2)
            y = parent_y + max(0, (parent_h - height) // 3)
        else:
            x = max(0, (screen_w - width) // 2)
            y = max(0, (screen_h - height) // 3)
        x = min(max(0, x), max(0, screen_w - width))
        y = min(max(0, y), max(0, screen_h - height))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _take_grab(self) -> None:
        try:
            current = self.grab_current()
        except tk.TclError:
            return
        if current is not None and current is not self:
            self._prev_grab = current
            try:
                current.grab_release()
            except tk.TclError:
                pass
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _yes(self) -> None:
        self.result = True
        self.close()

    def _no(self) -> None:
        self.result = False
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.grab_current() is self:
                self.grab_release()
        except tk.TclError:
            pass
        prev = self._prev_grab
        self._prev_grab = None
        try:
            self.destroy()
        except tk.TclError:
            pass
        if prev is not None:
            try:
                if prev.winfo_exists():
                    prev.grab_set()
                    prev.lift()
            except tk.TclError:
                pass


def confirm(
    parent,
    *,
    title: str,
    message: str,
    yes_text: str = "确定",
    no_text: str = "取消",
) -> bool:
    """同步确认框：返回用户是否点了 yes（深色，不碰系统 messagebox）。"""
    dialog = MessageDialog(
        parent, title=title, message=message, yes_text=yes_text, no_text=no_text
    )
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        return False
    return bool(dialog.result)


def show_info(parent, *, title: str, message: str, button_text: str = "知道了") -> None:
    dialog = MessageDialog(
        parent, title=title, message=message, yes_text=button_text, info_only=True
    )
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        pass


__all__ = [
    "rounded_rect_points",
    "apply_dark_titlebar",
    "set_enabled",
    "fit_text",
    "card_title",
    "RoundedCard",
    "PrimaryButton",
    "GhostButton",
    "LinkButton",
    "Pill",
    "ChipFlow",
    "SegmentedTabs",
    "Segmented",
    "SlimProgress",
    "DarkEntry",
    "MessageDialog",
    "confirm",
    "show_info",
]
