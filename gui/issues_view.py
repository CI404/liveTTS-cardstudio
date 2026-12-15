"""校验结果控件（两页共用的唯一 issue 渲染处）。

校验结果这块的硬要求都在这里落实：
* 展示顺序 error → warning → info，同级别按 code 升序（不是按核心引擎返回顺序）；
* 每条显示 ``code + message``，``path`` 单独一行，``hint`` 收在「展开建议」里，
  绝不直接堆在列表里；
* 三个级别各有自己的颜色：错误红、警告琥珀、提示蓝 —— warning 不能是红色；
* 不吞错误：所有 issue 都渲染，不允许"只显示第一条"。

另外把 ``parsable / ok / importable`` 三个结论做成独立 chip（双轨判断）：
"结构能解析"与"当前 App 会导入"是两件事，旧 v1 无语音卡就是典型反例。

视觉（深色主题）：
* 标题行 = 卡片标题 + 三个可点击的计数 pill + 右侧三轨 chip；
* issue 行 = 左侧 3px 级别色条 + 等宽 code 徽标 + message + path 小字 + 展开按钮，
  hover 整行底色变 PANEL_2；展开的 hint 用左侧细线 + PANEL_2 底表示"这是解释"。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

try:  # 允许 gui.app 以脚本或包两种方式导入
    from . import theme
    from . import widgets
except ImportError:  # pragma: no cover - 兜底：直接跑本文件时
    import theme  # type: ignore[no-redef]
    import widgets  # type: ignore[no-redef]


class IssuesView(tk.Frame):
    """可滚动的校验结果面板；一个页面一个实例，两个页面共用同一实现。

    ``compact=True`` 是打包向导第 4 步用的「结论摘要 + 列表」拆分布局：
    摘要（结论句 + 计数 + 三轨 chip）不再由本控件自己摆放，而是通过
    ``self.summary`` 交给调用方放进「校验结果」卡片（``summary_master`` 指定
    摘要的父容器，必须是调用方卡片里的 Frame）；``self`` 只保留可滚动的
    issue 列表/引导区，从而能排在「模型概况 / 语言行」之后。
    """

    def __init__(
        self,
        master,
        *,
        context: str = "pack",
        compact: bool = False,
        summary_master: tk.Misc | None = None,
        summary_surface: str | None = None,
    ):
        super().__init__(master, bg=theme.PANEL)
        # context 决定结论文案：打包页说"修复后才能打包"，体检页说"用打包页重打包"。
        self._context = context if context in ("pack", "inspect") else "pack"
        self._compact = bool(compact)
        self._summary_bg = summary_surface or (theme.PANEL_2 if self._compact else theme.PANEL)
        self._pill_neutral_fill = theme.PANEL if self._compact else theme.PANEL_2
        self._summary_master = summary_master if summary_master is not None else self
        self._report: dict | None = None
        self._issues: list[dict] = []
        self._rows: list[dict] = []
        self._counts = {"error": 0, "warning": 0, "info": 0}
        self._guide_text = ""
        self._last_width = 0

        self.grid_rowconfigure(0 if self._compact else 1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()
        self._build_body()
        if self._compact:
            # 摘要不归本控件摆放：调用方负责 grid(self.summary)。
            self.summary.bind("<Configure>", self._on_summary_configure, add="+")
        # 面板宽度变化时重算折行（只在宽度真的变了才做，避免反复 reflow）
        self.bind("<Configure>", self._on_view_configure)

        self.clear("尚未校验：选择素材文件夹或 .lcard 后会自动显示结果。")

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        bg = self._summary_bg
        header = tk.Frame(self._summary_master, bg=bg)
        self.summary = header
        header.grid_columnconfigure(0, weight=1)

        # 第一行：卡片标题 + 三个级别计数 pill（点一下滚到对应级别的第一条）
        line1 = tk.Frame(header, bg=bg)
        line1.grid(row=0, column=0, sticky="ew")

        self._badges: dict[str, widgets.Pill] = {}
        badges_row = tk.Frame(line1, bg=bg)
        for level in ("error", "warning", "info"):
            pill = widgets.Pill(
                badges_row,
                text=f"{theme.LEVEL_MARK[level]} {theme.LEVEL_NAME[level]} 0",
                fg=theme.TEXT_DIM,
                fill=self._pill_neutral_fill,
                border=theme.LINE,
                font=theme.SMALL,
                height=22,
                padx=10,
                surface=bg,
                command=lambda lv=level: self._scroll_to_level(lv),
            )
            pill.pack(side="left", padx=(0, theme.px(6)))
            self._badges[level] = pill
        self._badges_row = badges_row

        if self._compact:
            # 紧凑模式（向导第 4 步）：结论句放最前、字号加大；计数 pill 靠右。
            line1.grid_columnconfigure(0, weight=1)
            self._verdict_label = tk.Label(
                line1, text="", bg=bg, fg=theme.TEXT, font=theme.H2,
                anchor="w", justify="left", wraplength=theme.px(420),
            )
            self._verdict_label.grid(
                row=0, column=0, sticky="w", padx=(0, theme.px(12))
            )
            badges_row.grid(row=0, column=1, sticky="ne")
        else:
            line1.grid_columnconfigure(1, weight=1)
            tk.Label(
                line1, text="校验结果", bg=bg, fg=theme.TEXT,
                font=theme.H2, anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=(0, theme.px(12)))
            badges_row.grid(row=0, column=1, sticky="w")
            self._verdict_label = tk.Label(
                header,
                text="",
                bg=bg,
                fg=theme.TEXT,
                font=theme.BODY,
                anchor="w",
                justify="left",
                wraplength=theme.px(420),
            )

        # 第二行：三轨 chip（parsable / ok / importable，双轨判断）
        line2 = tk.Frame(header, bg=bg)
        line2.grid(
            row=1, column=0, sticky="ew",
            pady=(theme.px(8 if self._compact else 6), 0),
        )
        self._chips: dict[str, widgets.Pill] = {}
        for key, caption in (
            ("parsable", "可解析 parsable"),
            ("ok", "校验 ok"),
            ("importable", "可导入 importable"),
        ):
            pill = widgets.Pill(
                line2,
                text=f"{caption}：—",
                fg=theme.TEXT_SUB,
                fill=self._pill_neutral_fill,
                border=theme.LINE,
                font=theme.SMALL,
                height=22,
                padx=10,
                surface=bg,
                command=lambda k=key: self._scroll_to_track(k),
            )
            pill.pack(side="left", padx=(0, theme.px(6)))
            self._chips[key] = pill

        if not self._compact:
            # 第三行：结论句（占满整行宽度；长结论折行而不是被裁掉）
            self._verdict_label.grid(
                row=2, column=0, sticky="ew", pady=(theme.px(6), 0)
            )

        self._note_label = tk.Label(
            header,
            text="",
            bg=bg,
            fg=theme.ERROR,
            font=theme.SMALL,
            anchor="w",
            justify="left",
            wraplength=theme.px(420),
        )
        self._note_label.grid(
            row=2 if self._compact else 3, column=0, sticky="ew",
            pady=(theme.px(2), 0),
        )
        self._note_label.grid_remove()

        if not self._compact:
            header.grid(row=0, column=0, sticky="ew")

    def _build_body(self) -> None:
        body = tk.Frame(self, bg=theme.PANEL)
        body.grid(
            row=0 if self._compact else 1, column=0, sticky="nsew",
            pady=(0 if self._compact else theme.px(8), 0),
        )
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        # --- 引导文本（未校验时显示，最小素材清单的目录树就放这里） ---------
        self._guide_frame = tk.Frame(body, bg=theme.PANEL)
        self._guide_frame.grid(row=0, column=0, sticky="nsew")
        self._guide_frame.grid_rowconfigure(0, weight=1)
        self._guide_frame.grid_columnconfigure(0, weight=1)
        self._guide = tk.Text(
            self._guide_frame,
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
            pady=theme.px(8),
            height=8,
        )
        self._guide.grid(row=0, column=0, sticky="nsew")
        guide_ys = ttk.Scrollbar(self._guide_frame, orient="vertical", command=self._guide.yview)
        guide_ys.grid(row=0, column=1, sticky="ns", padx=(theme.px(6), 0))
        guide_xs = ttk.Scrollbar(self._guide_frame, orient="horizontal", command=self._guide.xview)
        guide_xs.grid(row=1, column=0, sticky="ew", pady=(theme.px(6), 0))
        self._guide.configure(yscrollcommand=guide_ys.set, xscrollcommand=guide_xs.set)

        # --- issue 列表 --------------------------------------------------
        self._list_frame = tk.Frame(body, bg=theme.PANEL)
        self._list_frame.grid(row=0, column=0, sticky="nsew")
        self._list_frame.grid_rowconfigure(0, weight=1)
        self._list_frame.grid_columnconfigure(0, weight=1)

        self._canvas = tk.Canvas(
            self._list_frame, bg=theme.PANEL, highlightthickness=0, bd=0
        )
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._vbar = ttk.Scrollbar(
            self._list_frame, orient="vertical", command=self._canvas.yview
        )
        self._vbar.grid(row=0, column=1, sticky="ns", padx=(theme.px(6), 0))
        self._canvas.configure(yscrollcommand=self._vbar.set)

        self._inner = tk.Frame(self._canvas, bg=theme.PANEL)
        self._window_id = self._canvas.create_window((0, 0), window=self._inner, anchor="nw")
        self._canvas.bind("<Configure>", self._on_canvas_configure)
        self._inner.bind("<Configure>", self._on_inner_configure)
        self._bind_wheel(self._canvas)
        self._bind_wheel(self._inner)

        self._show_guide()

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    def set_report(self, report: dict | None) -> None:
        """渲染一份校验报告（字段形状与核心引擎返回的报告一致）。"""
        if not isinstance(report, dict) or not report:
            self.clear()
            return

        self._report = report
        raw_issues = report.get("issues") or []
        self._issues = [
            self._normalize_issue(item) for item in raw_issues if isinstance(item, dict)
        ]
        self._issues.sort(
            key=lambda item: (theme.LEVEL_ORDER.get(item["level"], 3), item["code"])
        )
        self._counts = {
            level: sum(1 for item in self._issues if item["level"] == level)
            for level in ("error", "warning", "info")
        }

        self._refresh_badges()
        self._refresh_chips()
        self._refresh_verdict()
        self._render_rows()
        self._show_list()

    def set_guide_text(self, text: str) -> None:
        """未校验/校验中显示引导或进度文字。"""
        self._guide_text = text
        if self._report is None:
            self._set_guide(text)
            self._show_guide()

    def set_busy(self, text: str) -> None:
        """进入"正在校验…"状态：清空旧结果但保留引导区。"""
        self.clear(text)
        self._verdict_label.configure(text=text, fg=theme.TEXT_SUB)

    def clear(self, guide_text: str | None = None) -> None:
        """回到未校验状态。"""
        self._report = None
        self._issues = []
        self._counts = {"error": 0, "warning": 0, "info": 0}
        self._refresh_badges()
        for key in ("parsable", "ok", "importable"):
            self._chips[key].set(
                text=self._chip_text(key, None),
                fg=theme.TEXT_SUB,
                fill=self._pill_neutral_fill,
                border=theme.LINE,
            )
        self._verdict_label.configure(text="尚未校验。", fg=theme.TEXT_SUB)
        self._note_label.grid_remove()
        self._render_rows()
        if guide_text is not None:
            self._guide_text = guide_text
        self._set_guide(self._guide_text)
        self._show_guide()

    def counts(self) -> dict[str, int]:
        return dict(self._counts)

    def has_errors(self) -> bool:
        return self._counts.get("error", 0) > 0

    def report(self) -> dict | None:
        return self._report

    def verdict_text(self) -> str:
        return self._verdict_label.cget("text")

    def expand_first_hint(self) -> bool:
        """展开第一条带 hint 的建议（冒烟测试用，顺便方便自动化工具截图）。"""
        for info in self._rows:
            button = info.get("toggle_btn")
            if button is not None:
                button.invoke()
                self.update_idletasks()
                # 展开后把 hint 滚进可视区，否则它落在列表底部看不到
                if info.get("hint") is not None:
                    self._reveal(info["row"], info["hint"])
                return True
        return False

    def _reveal(self, row: tk.Misc, hint: tk.Misc) -> None:
        """把「行 + hint」滚进可视区。

        放得下就对齐行首；放不下（长 hint）就把 hint 顶到可视区上方一点，
        因为用户点「展开建议」就是想读那段解释，行首被滚走是可接受的。
        """
        try:
            total = max(1, self._inner.winfo_reqheight())
            view_h = self._canvas.winfo_height()
            row_y = row.winfo_rooty() - self._inner.winfo_rooty()
            hint_y = hint.winfo_rooty() - self._inner.winfo_rooty()
            hint_bottom = hint_y + hint.winfo_height()
            if hint_bottom <= view_h and row_y >= 0:
                return
            target = hint_y if (hint_bottom - row_y) > view_h else row_y
            target = max(0, target - theme.px(8))
            self._canvas.yview_moveto(max(0.0, min(1.0, target / total)))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 状态渲染
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_issue(raw: dict) -> dict:
        level = str(raw.get("level") or "info").strip().lower()
        if level not in theme.LEVEL_ORDER:
            level = "info"
        return {
            "level": level,
            "code": str(raw.get("code") or "?").strip(),
            "message": str(raw.get("message") or "").strip(),
            "path": str(raw.get("path") or "").strip(),
            "hint": str(raw.get("hint") or "").strip(),
        }

    def _refresh_badges(self) -> None:
        for level, pill in self._badges.items():
            n = self._counts.get(level, 0)
            if n:
                pill.set(
                    text=f"{theme.LEVEL_MARK[level]} {theme.LEVEL_NAME[level]} {n}",
                    fg=theme.LEVEL_FG[level],
                    fill=theme.LEVEL_BAR_BG[level],
                    border=theme.LEVEL_BAR_BG[level],
                )
            else:
                pill.set(
                    text=f"{theme.LEVEL_MARK[level]} {theme.LEVEL_NAME[level]} 0",
                    fg=theme.TEXT_DIM,
                    fill=self._pill_neutral_fill,
                    border=theme.LINE,
                )

    def _chip_text(self, key: str, value: bool | None) -> str:
        """三轨 chip 文案：主窗口沿用带英文字段的旧文案；向导里用短中文 + ✓/✗。"""
        if self._compact:
            caption = {
                "parsable": "可解析",
                "ok": "校验通过",
                "importable": "可导入",
            }.get(key, key)
            if value is True:
                return f"{caption} ✓"
            if value is False:
                return f"{caption} ✗"
            return f"{caption} —"
        caption = {
            "parsable": "可解析 parsable",
            "ok": "校验 ok",
            "importable": "可导入 importable",
        }.get(key, key)
        if isinstance(value, bool):
            return f"{caption}：{'是' if value else '否'}"
        return f"{caption}：—"

    def _refresh_chips(self) -> None:
        report = self._report or {}
        for key in ("parsable", "ok", "importable"):
            value = report.get(key)
            if isinstance(value, bool):
                ok = value
                self._chips[key].set(
                    text=self._chip_text(key, ok),
                    fg=theme.OK if ok else theme.ERROR,
                    fill=theme.OK_BG if ok else theme.ERROR_BG,
                    border=theme.OK_BG if ok else theme.ERROR_BG,
                )
            else:
                self._chips[key].set(
                    text=self._chip_text(key, None),
                    fg=theme.TEXT_SUB,
                    fill=self._pill_neutral_fill,
                    border=theme.LINE,
                )

    def _refresh_verdict(self) -> None:
        text, color = self._verdict_text()
        self._verdict_label.configure(text=text, fg=color)

        report = self._report or {}
        # 双轨结论自相矛盾时提醒用户（核心引擎 bug 不该被界面掩盖）
        n_err = self._counts.get("error", 0)
        inconsistent = n_err > 0 and (
            report.get("ok") is True or report.get("importable") is True
        )
        if inconsistent:
            self._note_label.configure(
                text="注：报告里的 ok / importable 与错误条目不一致，请以问题列表为准。"
            )
            self._note_label.grid()
        else:
            self._note_label.grid_remove()

    def _verdict_text(self) -> tuple[str, str]:
        report = self._report or {}
        parsable = report.get("parsable") is True
        ok = report.get("ok") is True
        importable = report.get("importable") is True
        n_err = self._counts.get("error", 0)
        n_warn = self._counts.get("warning", 0)
        codes = {item["code"] for item in self._issues}

        if not parsable:
            return (
                "结构无法解析：读不出 zip / manifest，无法解包或重新打包。请按下面的错误逐条修复。",
                theme.ERROR,
            )
        if ok and importable:
            if n_warn:
                return (
                    f"校验通过，当前 App 可以导入。另有 {n_warn} 条警告（琥珀色），不影响导入。",
                    theme.OK,
                )
            return ("校验通过，当前 App 可以导入。", theme.OK)

        if not importable:
            missing_voice = bool({"E3006", "E3007"} & codes)
            reason = "缺少语音" if missing_voice else "缺少当前 App 要求的必需内容"
            prefix = "结构完整" if missing_voice else "结构可以解析"
            text = f"{prefix}，但当前 App 版本会拒绝导入（{reason}）。"
            if self._context == "inspect":
                text += "用「打包」页重新打包可修复。"
            else:
                text += "修复下面的错误后重新校验即可打包。"
            if n_err:
                text += f"（共 {n_err} 个错误）"
            return (text, theme.WARN)

        # parsable=True, importable=True, ok=False：报告自身矛盾，保守提示
        if n_err:
            return (f"存在 {n_err} 个错误，当前 App 会拒绝导入。", theme.ERROR)
        return ("校验报告未通过（ok=False），但问题列表里没有错误条目，请以问题列表为准。", theme.ERROR)

    # ------------------------------------------------------------------
    # 列表渲染
    # ------------------------------------------------------------------

    def _render_rows(self) -> None:
        for child in self._inner.winfo_children():
            child.destroy()
        self._rows = []

        if not self._issues:
            tk.Label(
                self._inner,
                text="没有发现问题。",
                bg=theme.PANEL,
                fg=theme.TEXT_DIM,
                font=theme.BODY,
            ).pack(anchor="w", padx=theme.px(14), pady=theme.px(12))
            self._refresh_scrollregion()
            return

        for index, issue in enumerate(self._issues):
            if index:
                tk.Frame(self._inner, bg=theme.LINE, height=1).pack(fill="x")
            self._build_row(issue)

        self.update_idletasks()
        self._apply_wrap(self._canvas.winfo_width())
        self._refresh_scrollregion()

    def _build_row(self, issue: dict) -> None:
        level = issue["level"]
        accent = theme.LEVEL_ACCENT[level]
        fg = theme.LEVEL_FG[level]

        row = tk.Frame(self._inner, bg=theme.PANEL)
        row.pack(fill="x")
        tk.Frame(row, bg=accent, width=theme.px(3)).pack(side="left", fill="y")

        content = tk.Frame(row, bg=theme.PANEL)
        content.pack(
            side="left", fill="both", expand=True,
            padx=(theme.px(10), theme.px(8)), pady=theme.px(7),
        )

        line = tk.Frame(content, bg=theme.PANEL)
        line.pack(fill="x")

        # code 徽标：小号等宽字体，底色=该级别的深底（错误红底 / 警告琥珀底 / 提示蓝底）
        code_pill = widgets.Pill(
            line,
            text=issue["code"],
            fg=fg,
            fill=theme.LEVEL_BAR_BG[level],
            border=theme.LEVEL_BAR_BG[level],
            font=theme.MONO,
            height=20,
            padx=7,
            surface=theme.PANEL,
        )
        code_pill.pack(side="left", anchor="n")

        message = issue["message"] or "（核心引擎没有提供说明文字）"
        msg_lbl = tk.Label(
            line,
            text=message,
            bg=theme.PANEL,
            fg=theme.TEXT,
            font=theme.BODY,
            justify="left",
            anchor="w",
            wraplength=theme.px(600),
        )
        msg_lbl.pack(side="left", fill="x", expand=True, padx=(theme.px(10), theme.px(8)))

        hover_widgets: list[tk.Misc] = [row, content, line, msg_lbl]

        path_lbl = None
        if issue["path"]:
            path_lbl = tk.Label(
                content,
                text=f"路径：{issue['path']}",
                bg=theme.PANEL,
                fg=theme.TEXT_DIM,
                font=theme.SMALL,
                anchor="w",
                justify="left",
                wraplength=theme.px(600),
            )
            path_lbl.pack(fill="x", pady=(theme.px(2), 0))
            hover_widgets.append(path_lbl)

        hint_box = None
        hint_lbl = None
        toggle_btn = None
        if issue["hint"]:
            hint_box = tk.Frame(content, bg=theme.PANEL_2)
            tk.Frame(hint_box, bg=theme.LINE, width=max(2, theme.px(2))).pack(
                side="left", fill="y"
            )
            hint_lbl = tk.Label(
                hint_box,
                text=issue["hint"],
                bg=theme.PANEL_2,
                fg=theme.TEXT_SUB,
                font=theme.SMALL,
                justify="left",
                anchor="w",
                padx=theme.px(10),
                pady=theme.px(7),
                wraplength=theme.px(600),
            )
            hint_lbl.pack(side="left", fill="both", expand=True)
            expanded = {"value": False}

            toggle_btn = widgets.Pill(
                line,
                text="展开建议 ▸",
                fg=theme.TEXT_SUB,
                fill=theme.PANEL,
                border=theme.LINE,
                font=theme.SMALL,
                height=22,
                padx=10,
                surface=theme.PANEL,
                hover_fg=theme.ACCENT,
                hover_fill=theme.PANEL_2,
                command=lambda: toggle(),
            )
            toggle_btn.pack(side="right", anchor="n")

            def toggle() -> None:
                expanded["value"] = not expanded["value"]
                if expanded["value"]:
                    hint_box.pack(fill="x", pady=(theme.px(6), 0))
                    toggle_btn.set(text="收起建议 ▾")
                    self.update_idletasks()
                    self._reveal(row, hint_lbl)
                else:
                    hint_box.pack_forget()
                    toggle_btn.set(text="展开建议 ▸")
                self._refresh_scrollregion()
        else:
            tk.Label(
                line, text="—", bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL
            ).pack(side="right", anchor="n")

        for widget in hover_widgets:
            self._bind_wheel(widget)
        self._bind_hover(row, hover_widgets)
        if hint_lbl is not None:
            self._bind_wheel(hint_lbl)
            self._bind_wheel(hint_box)

        self._rows.append(
            {
                "level": level,
                "code": issue["code"],
                "row": row,
                "msg": msg_lbl,
                "hint": hint_lbl,
                "path": path_lbl,
                "toggle_btn": toggle_btn,
            }
        )

    # ------------------------------------------------------------------
    # hover / 滚动 / 尺寸
    # ------------------------------------------------------------------

    def _bind_hover(self, row: tk.Misc, widgets_list: list[tk.Misc]) -> None:
        """整行 hover 变 PANEL_2。

        每个子控件都绑 Enter/Leave：光标在子控件之间移动时 Leave 会先触发，
        所以离开时延迟 30ms 再确认指针是否仍在整行内，避免闪烁。
        """

        def paint(color: str) -> None:
            for widget in widgets_list:
                try:
                    widget.configure(bg=color)
                except tk.TclError:
                    pass

        def on_enter(_event=None) -> None:
            paint(theme.PANEL_2)

        def on_leave(_event=None) -> None:
            try:
                self.after(30, lambda: verify())
            except tk.TclError:
                pass

        def verify() -> None:
            try:
                target = row.winfo_containing(*row.winfo_pointerxy())
            except (tk.TclError, TypeError):
                target = None
            while target is not None:
                if target is row:
                    return
                try:
                    target = target.master
                except AttributeError:
                    break
            paint(theme.PANEL)

        for widget in widgets_list:
            widget.bind("<Enter>", on_enter, add="+")
            widget.bind("<Leave>", on_leave, add="+")

    def _bind_wheel(self, widget: tk.Misc) -> None:
        widget.bind("<MouseWheel>", self._on_mousewheel)

    def _on_mousewheel(self, event) -> str:
        if self._canvas.winfo_height() >= self._inner.winfo_reqheight():
            return "break"
        delta = int(-1 * (event.delta / 120)) if event.delta else 0
        if delta:
            self._canvas.yview_scroll(delta, "units")
        return "break"

    def _on_inner_configure(self, _event=None) -> None:
        self._refresh_scrollregion()

    def _refresh_scrollregion(self) -> None:
        try:
            self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        except tk.TclError:
            pass

    def _on_canvas_configure(self, event) -> None:
        self._canvas.itemconfigure(self._window_id, width=event.width)
        self._apply_wrap(event.width)

    def _on_view_configure(self, event) -> None:
        if event.width == self._last_width:
            return
        self._last_width = event.width
        self._apply_wrap(self._canvas.winfo_width() or event.width)

    def _on_summary_configure(self, event=None) -> None:
        """紧凑模式：摘要卡片宽度变化时重算结论句折行（给右侧计数 pill 让位）。"""
        if not self._compact:
            return
        width = int(getattr(event, "width", 0) or self.summary.winfo_width() or 0)
        if width <= 1:
            return
        badges_w = self._badges_row.winfo_reqwidth()
        wrap = max(theme.px(220), width - badges_w - theme.px(20))
        try:
            self._verdict_label.configure(wraplength=wrap)
            self._note_label.configure(wraplength=max(theme.px(200), width - theme.px(4)))
        except tk.TclError:
            pass

    def _apply_wrap(self, width: int) -> None:
        width = max(width, theme.px(320))
        wrap_msg = max(theme.px(260), width - theme.px(170))
        wrap_hint = max(theme.px(260), width - theme.px(60))
        for info in self._rows:
            info["msg"].configure(wraplength=wrap_msg)
            if info["hint"] is not None:
                info["hint"].configure(wraplength=wrap_hint)
            if info.get("path") is not None:
                info["path"].configure(wraplength=wrap_msg)
        if self._compact:
            # 结论句在摘要卡片里，宽度跟卡片走（由 _on_summary_configure 维护）。
            return
        # 结论句横跨整行：wraplength 必须跟整块面板的实际宽度走，
        # 否则 label 会按旧宽度折行（在窄窗口里尤其明显）。
        view_width = self.winfo_width()
        if view_width <= 1:
            view_width = width + theme.px(30)
        wrap_verdict = max(theme.px(200), view_width - theme.px(6))
        self._verdict_label.configure(wraplength=wrap_verdict)
        self._note_label.configure(wraplength=wrap_verdict)

    def _scroll_to_level(self, level: str) -> None:
        for info in self._rows:
            if info["level"] == level:
                total = max(1, self._inner.winfo_reqheight())
                y = info["row"].winfo_y()
                self._canvas.yview_moveto(max(0.0, min(1.0, y / total)))
                return
        # 没有该级别的条目：滚回顶部，避免用户以为点了没反应
        self._canvas.yview_moveto(0.0)

    def _scroll_to_track(self, key: str) -> None:
        """点三轨 chip = 回到报告顶部看结论行（结论行在列表上方）。"""
        self._canvas.yview_moveto(0.0)

    # ------------------------------------------------------------------
    # 引导区
    # ------------------------------------------------------------------

    def _set_guide(self, text: str) -> None:
        self._guide.configure(state="normal")
        self._guide.delete("1.0", "end")
        self._guide.insert("1.0", text or "")
        self._guide.configure(state="disabled")

    def _show_guide(self) -> None:
        self._list_frame.grid_remove()
        self._guide_frame.grid()

    def _show_list(self) -> None:
        self._guide_frame.grid_remove()
        self._list_frame.grid()
        self._refresh_scrollregion()


__all__ = ["IssuesView"]
