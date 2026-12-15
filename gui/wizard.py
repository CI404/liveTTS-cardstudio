"""打包向导：弹出的二级窗口，顶部横排 5 步 + 内容区，一步一步走到打包成功。

5 步（用户定的语义）：① 上传外观 → ② 上传语音 → ③ 卡片信息 → ④ 检查素材 → ⑤ 打包完成。
第 1/2 步分别选 Live2D 模型目录和语音包目录，控制器在临时目录里组装成打包器要求
的单根目录再校验、打包；用户不需要手工把 ``live2d/`` 和 ``vits/`` 摆到一起。

设计约定（与 ``pack_tab.py`` 的分工）：

* **状态不在本模块**：输入直接绑 ``PackTab`` 的 StringVar，组装/校验/打包任务都在
  ``PackTab``；本模块只负责「当前第几步 + 每步怎么画 + 按钮何时可用 + 选择框」；
* 控制器通过 ``PackTab._notify()`` 把事件推过来（``on_prepare_*`` / ``on_pack_*``），
  本模块从不自己起线程；
* 门禁只有一份：外观/语音是否完整问 ``controller.appearance/voice``，ID 问
  ``controller.id_problem()``，输出路径问 ``controller.output_problem()``，
  错误/警告计数问 ``controller.issues.counts()``。

视觉沿用 ``theme.py`` 色板与 ``widgets.py`` 自绘控件。布局约定：顶部一条窄的
「打包角色卡 + 5 步步骤条」（只有数字 + 短标签）；每步内容是一张卡片，卡片里
先给「第 X 步 · 共 5 步 / 标题 / 一句话说明」，再放语义子卡片；底部固定
「取消 / 上一步 / 下一步（主按钮）」。步骤条状态：当前 = ACCENT 实心圆 +
ACCENT 加粗标签，已完成 = OK_BG 圆 + ACCENT 数字，未开始 = PANEL_2 圆 + TEXT_DIM。
"""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

try:  # 允许 gui.app 以脚本或包两种方式导入
    from . import theme
    from . import widgets
    from .issues_view import IssuesView
    from .pack_tab import (
        CONFIDENCE_LABELS,
        KIND_LIVE2D,
        KIND_MODEL3D,
        KIND_VOICE,
        describe_basis,
        human_bytes,
        open_path_folder,
    )
except ImportError:  # pragma: no cover
    import theme  # type: ignore[no-redef]
    import widgets  # type: ignore[no-redef]
    from issues_view import IssuesView  # type: ignore[no-redef]
    from pack_tab import (  # type: ignore[no-redef]
        CONFIDENCE_LABELS,
        KIND_LIVE2D,
        KIND_MODEL3D,
        KIND_VOICE,
        describe_basis,
        human_bytes,
        open_path_folder,
    )


#: (序号, 标题, 本步的一句话说明)；步骤条只显示「数字 + 标题」，说明只在当前页标题下出现
STEPS = (
    (1, "上传外观", "选择外观类型和模型；没有外观也可以只打语音卡。"),
    (2, "上传语音", "选择语音包文件夹；选含 vits/ 的素材根目录也认。"),
    (3, "卡片信息", "填 ID 和名字；ID 会作为安装目录名，名字可留空。"),
    (4, "检查素材", "自动检查素材，确认没有红色错误后就能继续。"),
    (5, "打包完成", "选输出位置后开始打包；打包中可以取消。"),
)

#: 内容区正文可用宽度（设计像素）；窗口固定 880 宽，卡片内左右各留白后的约数
_WRAP = 720

#: 大卡实测 0.6 秒就能打完，成功后停 1.2 秒再说「完成」，避免进度条一闪而过。
RESULT_PAUSE_MS = 1200

_RESULT_HINTS = {
    "success": "打包成功，产物校验通过，可以直接导入 App。",
    "warning": "打包成功，可以导入；另有 {n} 条警告（不影响导入，建议看一遍）。",
    "error": "产物已生成，但校验发现 {n} 个错误 —— 当前 App 会拒绝导入，请修复后重新打包。",
}

_PTH_GUIDE = (
    "这里放的是 PyTorch 模型（例如 G_latest.pth），不是端上能用的 .ms 语音包。\n"
    "需要用转换工具把它转成 .ms：\n"
    r"python E:\liveTTS\converter\build_voice_pack.py --pth <模型.pth> --config <config.json> -o <输出目录>"
    "\n转完把 <输出目录>\\vits 选进来。"
)

_EMPTY_GUIDE = "这个目录里没有语音模型。语音包需要有 meta.json + text2dur.ms + mel2wav.ms 三个文件。"

_COUNT_LABELS = (
    ("vertices", "顶点"),
    ("triangles", "三角面"),
    ("materials", "材质"),
    ("bones", "骨骼"),
    ("morphs", "表情"),
)


def _counts_brief(counts) -> str:
    """把模型概况 counts 压成一行中文（不向用户暴露 counts 这种字段名）。"""
    if not isinstance(counts, dict):
        return ""
    parts = []
    for key, label in _COUNT_LABELS:
        value = counts.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        parts.append(f"{label} {int(value):,}")
    return " · ".join(parts)


_LANGUAGE_NAMES = {"ja": "日语", "zh": "中文"}


def _language_line(language) -> tuple[str, str]:
    """把 validate() / report.json 的 ``language`` 段翻成界面一行。

    返回 ``(文案, 级别)``：级别 ok=一致 / warn=未识别（按 other 处理）/ error=不一致。
    没有该键（v2 旧报告）、``voice=None``（无语音）或取值不合法时返回 ``("", "")``，
    界面不显示语言行。判定完全来自报告，GUI 不重新计算规则。
    """
    if not isinstance(language, dict):
        return "", ""
    voice = language.get("voice")
    if voice not in ("ja", "zh", "other"):
        return "", ""
    persona = language.get("persona")
    lines = language.get("lines")
    if language.get("consistent") is False:
        return f"语言不一致：voice={voice} · 人设={persona} · 台词={lines}", "error"
    if voice == "other":
        return "语言未识别（按 other 处理）", "warn"
    name = _LANGUAGE_NAMES.get(voice, voice)
    return f"语言：{name}（voice={voice} · 人设={persona} · 台词={lines}）", "ok"


class PackWizard(tk.Toplevel):
    """打包二级向导窗口（模态：``transient`` + ``grab_set``）。"""

    def __init__(self, parent, *, controller, app, start_step: int = 1):
        super().__init__(parent)
        self.controller = controller
        self.app = app
        self._parent = parent

        self._step = 1
        self._step_frames: dict[int, tk.Frame] = {}
        self._traces: list[tuple[tk.StringVar, str]] = []
        self._result_shown = False
        self._packing = False
        self._failed = False
        self._post_validate = False
        self._closing = False
        self._stepbar_cells: list[dict] = []
        self._hover_step = 0
        self._s3_report_token = None
        self._s3_issues: IssuesView | None = None
        self._s4_fold = None
        self._s4_bind_list = None
        self._result_fold = None
        self._chooser: "ModelChooser | None" = None
        self._pending_result = None
        self._result_after = None

        self.title("打包角色卡 — CardStudio")
        self.configure(bg=theme.BG)
        self.transient(parent)
        self.resizable(False, False)
        try:
            logo = getattr(app, "_logo_photo", None)
            if logo is not None:
                self.iconphoto(False, logo)
        except tk.TclError:
            pass

        # 先在隐藏状态把内容、尺寸、居中位置全部算好，再 deiconify：
        # 否则窗口会先出现在 (1,1)，布局完成后再跳到目标位置（用户实测的「窗口漂移」）。
        self.withdraw()
        self._build()
        # 先 attach 再显示第一步：第 4 步进入时会立刻起组装/校验，事件要能回到本窗口。
        self.controller.attach_wizard(self)
        self._bind_keys()
        self._show_step(max(1, min(5, int(start_step or 1))))
        self._place(parent)
        self._grab()
        self.bind("<Map>", lambda _e: widgets.apply_dark_titlebar(self), add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

    # ==================================================================
    # 构建
    # ==================================================================

    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # 顶栏：左边产品名，右边是精简步骤条（单行：圆点数字 + 短标签）
        bar = widgets.RoundedCard(self, surface=theme.BG, fill=theme.PANEL, pad=(18, 10))
        bar.grid(
            row=0, column=0, sticky="ew",
            padx=theme.px(16), pady=(theme.px(14), theme.px(8)),
        )
        bar_body = bar.body
        bar_body.grid_columnconfigure(1, weight=1)
        tk.Label(
            bar_body, text="打包角色卡", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.ui_font(12, bold=True), anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(0, theme.px(20)))
        self._build_stepbar(bar_body).grid(row=0, column=1, sticky="ew")
        self._bar = bar

        card = widgets.RoundedCard(self, pad=(20, 12))
        card.grid(
            row=2, column=0, sticky="nsew",
            padx=theme.px(16), pady=(theme.px(4), theme.px(6)),
        )
        self._content = card.body
        self._content.grid_rowconfigure(0, weight=1)
        self._content.grid_columnconfigure(0, weight=1)

        self._build_footer()

    def _build_stepbar(self, parent) -> tk.Frame:
        steps = tk.Frame(parent, bg=theme.PANEL)
        self._stepbar_body = steps
        for index in range(len(STEPS)):
            steps.grid_columnconfigure(index * 2, weight=1, uniform="steps")

        circle_size = theme.px(26)
        for index, (number, title, _desc) in enumerate(STEPS):
            cell = tk.Frame(steps, bg=theme.PANEL)
            cell.grid(row=0, column=index * 2, sticky="ew")
            group = tk.Frame(cell, bg=theme.PANEL)
            group.pack(anchor="center")
            top = tk.Frame(group, bg=theme.PANEL, height=circle_size, width=circle_size)
            top.pack(side="left")
            top.pack_propagate(False)
            circle = tk.Canvas(
                top, width=circle_size, height=circle_size, bg=theme.PANEL,
                highlightthickness=0, bd=0, takefocus=0,
            )
            circle.pack()

            title_label = tk.Label(
                group, text=title, bg=theme.PANEL, fg=theme.TEXT_DIM,
                font=theme.ui_font(10, bold=True), anchor="w",
            )
            title_label.pack(side="left", padx=(theme.px(7), 0))

            item = {
                "cell": cell,
                "group": group,
                "top": top,
                "circle": circle,
                "title": title_label,
            }
            self._stepbar_cells.append(item)
            for widget in (cell, group, top, circle, title_label):
                widget.bind(
                    "<Button-1>",
                    lambda _e, i=index: self._on_step_click(i),
                )
                widget.bind(
                    "<Enter>",
                    lambda _e, i=index: self._on_step_hover(i, True),
                )
                widget.bind(
                    "<Leave>",
                    lambda _e, i=index: self._on_step_hover(i, False),
                )
            if index < len(STEPS) - 1:
                tk.Label(
                    steps, text="›", bg=theme.PANEL, fg=theme.TEXT_DIM,
                    font=theme.BODY, anchor="center",
                ).grid(
                    row=0, column=index * 2 + 1,
                    padx=(theme.px(4), theme.px(4)),
                )
        self._update_stepbar()
        return steps

    def _build_footer(self) -> None:
        self._footer = tk.Frame(self, bg=theme.BG)
        self._footer.grid(
            row=3, column=0, sticky="ew",
            padx=theme.px(18), pady=(0, theme.px(14)),
        )
        self._footer.grid_columnconfigure(1, weight=1)

        self._cancel_btn = widgets.LinkButton(
            self._footer, text="取消", command=self._on_cancel, font=theme.BODY,
            hover_fg=theme.TEXT,
        )
        self._cancel_btn.grid(row=0, column=0, sticky="w", padx=(theme.px(4), 0))
        self._hint_label = tk.Label(
            self._footer, text="", bg=theme.BG, fg=theme.TEXT_DIM,
            font=theme.SMALL, anchor="w", justify="left",
            wraplength=theme.px(430),
        )
        self._hint_label.grid(
            row=0, column=1, sticky="w", padx=(theme.px(18), theme.px(12))
        )
        self._prev_btn = widgets.GhostButton(
            self._footer, text="上一步", command=self._on_prev, height=40, padx=20
        )
        self._prev_btn.grid(row=0, column=2, padx=(0, theme.px(10)))
        self._next_btn = widgets.PrimaryButton(
            self._footer, text="下一步", command=self._on_next, height=42, padx=26
        )
        self._next_btn.grid(row=0, column=3)

    # ------------------------------------------------------------------
    # 每步内容
    # ------------------------------------------------------------------

    @staticmethod
    def _page_head(parent, step: int) -> tk.Frame:
        """每步的标题区：步骤眉题 + 大标题 + 一行说明（说明只在当前页出现一次）。"""
        head = tk.Frame(parent, bg=theme.PANEL)
        head.grid_columnconfigure(0, weight=1)
        tk.Label(
            head, text=f"第 {step} 步 · 共 {len(STEPS)} 步", bg=theme.PANEL,
            fg=theme.ACCENT, font=theme.ui_font(9, bold=True), anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            head, text=STEPS[step - 1][1], bg=theme.PANEL, fg=theme.TEXT,
            font=theme.H1, anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(theme.px(2), 0))
        desc = STEPS[step - 1][2]
        if desc:
            tk.Label(
                head, text=desc, bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.BODY,
                anchor="w", justify="left", wraplength=theme.px(_WRAP),
            ).grid(row=2, column=0, sticky="w", pady=(theme.px(4), 0))
        return head

    def _step_frame(self) -> tk.Frame:
        frame = tk.Frame(self._content, bg=theme.PANEL)
        frame.grid_columnconfigure(0, weight=1)
        return frame

    @staticmethod
    def _sub_card(parent, *, pad: tuple[int, int] = (16, 14)) -> widgets.RoundedCard:
        """内容区里的语义子卡片：比外卡片亮一档的底色 + 1px 边框。"""
        return widgets.RoundedCard(
            parent, surface=theme.PANEL, fill=theme.PANEL_2, border=theme.LINE,
            pad=pad,
        )

    # ---- 第 1 步：上传外观 --------------------------------------------

    def _build_step_1(self) -> tk.Frame:
        frame = self._step_frame()
        self._page_head(frame, 1).grid(row=0, column=0, sticky="ew")

        type_row = tk.Frame(frame, bg=theme.PANEL)
        type_row.grid(row=1, column=0, sticky="w", pady=(theme.px(14), 0))
        tk.Label(
            type_row, text="外观类型", bg=theme.PANEL, fg=theme.TEXT_SUB,
            font=theme.SMALL, anchor="w",
        ).pack(side="left", padx=(0, theme.px(10)))
        widgets.Segmented(
            type_row,
            self.controller.kind_var,
            (
                (KIND_LIVE2D, "Live2D 模型"),
                (KIND_MODEL3D, "3D 模型（PMX / glTF）"),
                (KIND_VOICE, "只有语音"),
            ),
            surface=theme.PANEL,
        ).pack(side="left")

        card = self._sub_card(frame)
        self._s1_card = card
        card.grid(row=2, column=0, sticky="ew", pady=(theme.px(12), 0))
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        row = tk.Frame(body, bg=theme.PANEL_2)
        self._s1_row = row
        row.grid(row=0, column=0, columnspan=2, sticky="ew")
        row.grid_columnconfigure(0, weight=1)
        self._s1_entry = widgets.DarkEntry(
            row, textvariable=self.controller.src_var, font=theme.BODY
        )
        self._s1_entry.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(8)))
        self._s1_entry.bind("<Return>", lambda _e: self._rescan_appearance())
        self._s1_pick_btn = widgets.PrimaryButton(
            row, text="选择文件夹…", command=self._browse_appearance, height=38, padx=20
        )
        self._s1_pick_btn.grid(row=0, column=1)

        self._s1_status = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.H3,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 40),
        )
        self._s1_status.grid(row=1, column=0, sticky="ew", pady=(theme.px(12), 0))
        self._s1_alt_btn = widgets.LinkButton(
            body, text="重新识别", command=self._rescan_appearance,
            font=theme.SMALL, surface=theme.PANEL_2,
        )
        self._s1_alt_btn.grid(
            row=1, column=1, sticky="e", padx=(theme.px(12), 0),
            pady=(theme.px(12), 0),
        )
        self._s1_detail = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 20),
        )
        self._s1_detail.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(theme.px(4), 0)
        )
        self._s1_note = tk.Label(
            frame, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s1_note.grid(row=3, column=0, sticky="ew", pady=(theme.px(10), 0))
        return frame

    # ---- 第 2 步：上传语音 --------------------------------------------

    def _build_step_2(self) -> tk.Frame:
        frame = self._step_frame()
        self._page_head(frame, 2).grid(row=0, column=0, sticky="ew")

        card = self._sub_card(frame)
        card.grid(row=1, column=0, sticky="ew", pady=(theme.px(14), 0))
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        row = tk.Frame(body, bg=theme.PANEL_2)
        row.grid(row=0, column=0, columnspan=2, sticky="ew")
        row.grid_columnconfigure(0, weight=1)
        self._s2_entry = widgets.DarkEntry(
            row, textvariable=self.controller.voice_var, font=theme.BODY
        )
        self._s2_entry.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(8)))
        self._s2_entry.bind("<Return>", lambda _e: self._rescan_voice())
        widgets.PrimaryButton(
            row, text="选择文件夹…", command=self._browse_voice, height=38, padx=20
        ).grid(row=0, column=1)

        self._s2_status = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.H3,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 40),
        )
        self._s2_status.grid(row=1, column=0, sticky="ew", pady=(theme.px(12), 0))
        widgets.LinkButton(
            body, text="重新检测", command=self._rescan_voice,
            font=theme.SMALL, surface=theme.PANEL_2,
        ).grid(
            row=1, column=1, sticky="e", padx=(theme.px(12), 0),
            pady=(theme.px(12), 0),
        )
        self._s2_detail = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 20),
        )
        self._s2_detail.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(theme.px(4), 0)
        )
        self._s2_auto_btn = widgets.LinkButton(
            body, text="改用第 1 步目录里的 vits/", command=self._use_auto_voice,
            font=theme.SMALL, surface=theme.PANEL_2,
        )
        self._s2_auto_btn.grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(theme.px(8), 0)
        )
        self._s2_auto_btn.grid_remove()

        self._s2_guide_box = widgets.RoundedCard(
            frame, surface=theme.PANEL, fill=theme.WARN_BG,
            border=theme.WARN_BG, pad=(14, 10),
        )
        self._s2_guide_box.grid(row=2, column=0, sticky="ew", pady=(theme.px(10), 0))
        guide_body = self._s2_guide_box.body
        guide_body.grid_columnconfigure(0, weight=1)
        self._s2_guide = tk.Label(
            guide_body, text="", bg=theme.WARN_BG, fg=theme.WARN, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 30),
        )
        self._s2_guide.grid(row=0, column=0, sticky="ew")
        self._s2_guide_box.grid_remove()
        return frame

    # ---- 第 3 步：卡片信息 --------------------------------------------

    def _build_step_3(self) -> tk.Frame:
        frame = self._step_frame()
        self._page_head(frame, 3).grid(row=0, column=0, sticky="ew")

        card = self._sub_card(frame)
        card.grid(row=1, column=0, sticky="ew", pady=(theme.px(14), 0))
        body = card.body
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        tk.Label(
            body, text="ID", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, theme.px(4)))
        self._s3_id_entry = widgets.DarkEntry(
            body, textvariable=self.controller.id_var, font=theme.BODY
        )
        self._s3_id_entry.grid(row=1, column=0, columnspan=2, sticky="ew")
        self._s3_id_error = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 20),
        )
        self._s3_id_error.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(theme.px(4), 0)
        )

        tk.Label(
            body, text="名字", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(theme.px(14), theme.px(4)))
        self._s3_name_entry = widgets.DarkEntry(
            body, textvariable=self.controller.name_var, font=theme.BODY
        )
        self._s3_name_entry.grid(row=4, column=0, columnspan=2, sticky="ew")
        self._s3_name_hint = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_DIM, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 20),
        )
        self._s3_name_hint.grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(theme.px(4), 0)
        )

        tk.Label(
            body, text="副标题", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w",
        ).grid(row=6, column=0, sticky="w", pady=(theme.px(14), theme.px(4)))
        tk.Label(
            body, text="作者", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w",
        ).grid(
            row=6, column=1, sticky="w", padx=(theme.px(12), 0),
            pady=(theme.px(14), theme.px(4)),
        )
        self._s3_subtitle_entry = widgets.DarkEntry(
            body, textvariable=self.controller.subtitle_var, font=theme.BODY
        )
        self._s3_subtitle_entry.grid(row=7, column=0, sticky="ew", padx=(0, theme.px(12)))
        self._s3_author_entry = widgets.DarkEntry(
            body, textvariable=self.controller.author_var, font=theme.BODY
        )
        self._s3_author_entry.grid(row=7, column=1, sticky="ew")

        tk.Label(
            frame, text="取景", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(theme.px(14), theme.px(6)))
        view_row = tk.Frame(frame, bg=theme.PANEL)
        view_row.grid(row=3, column=0, sticky="w")
        widgets.Segmented(
            view_row,
            self.controller.view_var,
            (("auto", "auto 自动"), ("full", "full 全身"), ("bust", "bust 半身")),
            surface=theme.PANEL,
        ).pack(side="left")

        self._s3_optional = tk.Label(
            frame, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s3_optional.grid(
            row=4, column=0, sticky="ew", pady=(theme.px(10), 0)
        )

        self._traces.append(
            (
                self.controller.id_var,
                self.controller.id_var.trace_add(
                    "write", lambda *_a: self._refresh_id()
                ),
            )
        )
        return frame

    # ---- 第 4 步：检查素材 --------------------------------------------

    def _build_step_4(self) -> tk.Frame:
        frame = self._step_frame()
        frame.grid_rowconfigure(4, weight=1)

        head = self._page_head(frame, 4)
        head.grid(row=0, column=0, sticky="ew")
        widgets.GhostButton(
            head, text="重新检查", command=self._revalidate_material,
            height=32, padx=14,
        ).grid(row=0, column=1, rowspan=2, sticky="ne", padx=(theme.px(12), 0))

        # 结论卡（第一个语义块）：结论句 + 计数 + 三轨 chip，下面一行放进度/指引。
        card = self._sub_card(frame, pad=(16, 12))
        card.grid(row=1, column=0, sticky="ew", pady=(theme.px(12), 0))
        card_body = card.body
        card_body.grid_columnconfigure(0, weight=1)
        self._s4_issues = IssuesView(
            frame, context="pack", compact=True,
            summary_master=card_body, summary_surface=theme.PANEL_2,
        )
        self._s4_issues.summary.grid(row=0, column=0, sticky="ew")
        self._s4_note = tk.Label(
            card_body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 20),
        )
        self._s4_note.grid(row=1, column=0, sticky="ew", pady=(theme.px(6), 0))
        self._s4_note.grid_remove()

        # 摘要区（第二个语义块）：检查对象 / 模型概况 / 语言行。
        meta = tk.Frame(frame, bg=theme.PANEL)
        meta.grid(row=2, column=0, sticky="ew", pady=(theme.px(12), 0))
        meta.grid_columnconfigure(0, weight=1)
        self._s4_source = tk.Label(
            meta, text="", bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s4_source.grid(row=0, column=0, sticky="ew")
        self._s4_model = tk.Label(
            meta, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s4_model.grid(row=1, column=0, sticky="ew", pady=(theme.px(2), 0))
        self._s4_model.grid_remove()

        # v2.2 角色语言：只在 validate() 报告带 language 段且卡有语音时显示（旧路径不显示）。
        self._s4_language = tk.Label(
            meta, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s4_language.grid(row=2, column=0, sticky="ew", pady=(theme.px(2), 0))
        self._s4_language.grid_remove()

        # 问题列表（第三个语义块）：Issue 行按 error → warning → info 排序渲染。
        section = tk.Frame(frame, bg=theme.PANEL)
        section.grid(row=3, column=0, sticky="ew", pady=(theme.px(14), theme.px(6)))
        tk.Label(
            section, text="问题与提示", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.H3, anchor="w",
        ).pack(side="left")
        self._s4_issues.grid(row=4, column=0, sticky="nsew")

        tk.Frame(frame, bg=theme.LINE, height=1).grid(
            row=5, column=0, sticky="ew", pady=(theme.px(8), 0)
        )

        # 可选：绑定 Live2D 模型（默认收起；不填目录 = 完全跳过，不影响下一步）
        self._s4_fold = widgets.Fold(
            frame, title="可选：绑定 Live2D 模型", surface=theme.PANEL,
            body_surface=theme.PANEL,
        )
        self._s4_fold.grid(row=6, column=0, sticky="ew", pady=(theme.px(8), 0))
        fold_body = self._s4_fold.body

        lib_row = tk.Frame(fold_body, bg=theme.PANEL)
        lib_row.grid(row=0, column=0, sticky="ew", pady=(theme.px(8), 0))
        lib_row.grid_columnconfigure(0, weight=1)
        self._s4_lib_entry = widgets.DarkEntry(
            lib_row, textvariable=self.controller.library_var, font=theme.SMALL
        )
        self._s4_lib_entry.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(8)))
        self._s4_lib_entry.bind("<Return>", lambda _e: self._rescan_library())
        self._s4_lib_entry.bind("<FocusOut>", lambda _e: self._on_library_focus_out())
        widgets.GhostButton(
            lib_row, text="选择文件夹…", command=self._browse_library, height=30
        ).grid(row=0, column=1, padx=(0, theme.px(6)))
        widgets.GhostButton(
            lib_row, text="重新匹配", command=self._rescan_library, height=30
        ).grid(row=0, column=2)

        self._s4_bind_summary = tk.Label(
            fold_body, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(590),
        )
        self._s4_bind_summary.grid(
            row=1, column=0, sticky="ew", pady=(theme.px(8), 0)
        )

        self._s4_bind_list = tk.Listbox(
            fold_body,
            height=1,
            bg=theme.PANEL_2,
            fg=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            highlightthickness=0,
            bd=0,
            activestyle="none",
            font=theme.SMALL,
            exportselection=False,
        )
        self._s4_bind_list.grid(
            row=2, column=0, sticky="ew", pady=(theme.px(6), 0)
        )
        self._s4_bind_list.bind("<<ListboxSelect>>", self._on_binding_pick)
        self._s4_bind_list.grid_remove()

        bind_actions = tk.Frame(fold_body, bg=theme.PANEL)
        bind_actions.grid(row=3, column=0, sticky="w", pady=(theme.px(6), 0))
        self._s4_unbind_btn = widgets.GhostButton(
            bind_actions, text="不绑定", command=self._clear_binding, height=28, padx=12
        )
        self._s4_unbind_btn.pack(side="left")
        self._s4_unbind_btn.pack_forget()
        return frame

    # ---- 第 5 步：打包完成 --------------------------------------------

    def _build_step_5(self) -> tk.Frame:
        frame = self._step_frame()
        self._page_head(frame, 5).grid(row=0, column=0, sticky="ew")

        summary_card = self._sub_card(frame, pad=(16, 12))
        summary_card.grid(row=1, column=0, sticky="ew", pady=(theme.px(12), 0))
        summary = summary_card.body
        summary.grid_columnconfigure(1, weight=1)
        self._s5_summary: dict[str, tk.Label] = {}
        for index, (caption, key) in enumerate(
            (("外观", "src"), ("语音", "voice"), ("卡片", "id"), ("Live2D 绑定", "binding"))
        ):
            tk.Label(
                summary, text=caption, bg=theme.PANEL_2, fg=theme.TEXT_DIM,
                font=theme.SMALL, anchor="nw",
            ).grid(row=index, column=0, sticky="nw", pady=(0, theme.px(3)))
            label = tk.Label(
                summary, text="—", bg=theme.PANEL_2, fg=theme.TEXT_SUB,
                font=theme.SMALL, anchor="nw", justify="left",
                wraplength=theme.px(600),
            )
            label.grid(
                row=index, column=1, sticky="ew", padx=(theme.px(12), 0),
                pady=(0, theme.px(3)),
            )
            self._s5_summary[key] = label

        tk.Label(
            frame, text="输出文件", bg=theme.PANEL, fg=theme.TEXT, font=theme.H3,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(theme.px(14), theme.px(6)))
        out_row = tk.Frame(frame, bg=theme.PANEL)
        out_row.grid(row=3, column=0, sticky="ew")
        out_row.grid_columnconfigure(0, weight=1)
        self._s5_out_entry = widgets.DarkEntry(
            out_row, textvariable=self.controller.out_var, font=theme.BODY
        )
        self._s5_out_entry.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(8)))
        widgets.GhostButton(
            out_row, text="另存为…", command=self._choose_output, height=38, padx=16
        ).grid(row=0, column=1)

        self._s5_out_note = tk.Label(
            frame, text="", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s5_out_note.grid(row=4, column=0, sticky="ew", pady=(theme.px(6), 0))

        tools = tk.Frame(frame, bg=theme.PANEL)
        tools.grid(row=5, column=0, sticky="w", pady=(theme.px(8), 0))
        self._s5_create_btn = widgets.GhostButton(
            tools, text="创建该目录", command=self._create_output_dir, height=30
        )
        self._s5_create_btn.grid(row=0, column=0)
        self._s5_create_btn.grid_remove()
        self._s5_restore_btn = widgets.LinkButton(
            tools, text="恢复默认路径", command=self._restore_default_output,
            font=theme.SMALL, surface=theme.PANEL,
        )
        self._s5_restore_btn.grid(row=0, column=1)
        self._s5_created = tk.Label(
            frame, text="", bg=theme.PANEL, fg=theme.OK, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s5_created.grid(row=6, column=0, sticky="ew", pady=(theme.px(4), 0))

        progress_box = tk.Frame(frame, bg=theme.PANEL)
        progress_box.grid(row=7, column=0, sticky="ew", pady=(theme.px(18), 0))
        progress_box.grid_columnconfigure(0, weight=1)
        self._s5_progress = widgets.SlimProgress(
            progress_box, surface=theme.PANEL, height=12
        )
        self._s5_progress.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(10)))
        self._s5_pct = tk.Label(
            progress_box, text="0%", bg=theme.PANEL, fg=theme.TEXT_SUB,
            font=theme.SMALL, width=6, anchor="e",
        )
        self._s5_pct.grid(row=0, column=1)

        self._s5_info = tk.Label(
            frame, text="准备就绪：点右下角「开始打包」。", bg=theme.PANEL,
            fg=theme.TEXT_SUB, font=theme.SMALL, anchor="w", justify="left",
            wraplength=theme.px(_WRAP),
        )
        self._s5_info.grid(row=8, column=0, sticky="ew", pady=(theme.px(6), 0))

        self._s5_error = tk.Label(
            frame, text="", bg=theme.PANEL, fg=theme.ERROR, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        )
        self._s5_error.grid(row=9, column=0, sticky="ew", pady=(theme.px(6), 0))
        self._s5_error.grid_remove()

        self._s5_cancel_btn = widgets.GhostButton(
            frame, text="取消打包", command=self.controller.cancel_pack, height=30
        )
        self._s5_cancel_btn.grid(row=10, column=0, sticky="w", pady=(theme.px(8), 0))
        self._s5_cancel_btn.state(["disabled"])
        return frame

    # ==================================================================
    # 步骤条
    # ==================================================================

    def _draw_circle(self, canvas, number: int, state: str) -> None:
        size = theme.px(26)
        try:
            canvas.delete("all")
            if state == "done":
                # 已完成：深绿底 + 绿字（收敛），只有当前步是实心亮绿
                fill, outline, text = theme.OK_BG, theme.ACCENT_DK, theme.ACCENT
                width = 1
            elif state == "current":
                fill, outline, text = theme.ACCENT, theme.ACCENT, theme.ON_ACCENT
                width = 1
            else:
                fill, outline, text = theme.PANEL_2, theme.LINE, theme.TEXT_DIM
                width = 1
            inset = max(1, width)
            canvas.create_oval(
                inset, inset, size - inset, size - inset,
                fill=fill, outline=outline, width=width,
            )
            canvas.create_text(
                size / 2.0, size / 2.0, text=str(number), fill=text,
                font=theme.ui_font(10, bold=True),
            )
        except tk.TclError:
            return

    def _update_stepbar(self) -> None:
        current = 5 if self._result_shown else self._step
        for index, item in enumerate(self._stepbar_cells, start=1):
            if self._result_shown or index < current:
                state = "done"
            elif index == current:
                state = "current"
            else:
                state = "pending"
            self._draw_circle(item["circle"], index, state)

            clickable = (
                (index < current)
                and not self._result_shown
                and not self._packing
                and not self.controller.is_busy
            )
            if state == "done":
                title_fg = (
                    theme.ACCENT
                    if (self._hover_step == index and clickable)
                    else theme.TEXT_SUB
                )
            elif state == "current":
                title_fg = theme.ACCENT
            else:
                title_fg = theme.TEXT_DIM
            cursor = "hand2" if clickable else "arrow"
            item["title"].configure(fg=title_fg, cursor=cursor)
            item["cell"].configure(cursor=cursor)
            item["group"].configure(cursor=cursor)
            item["top"].configure(cursor=cursor)
            item["circle"].configure(cursor=cursor)

    def _step_clickable(self, index: int) -> bool:
        """index 是 0 基的格子下标；只有「已经走过的步骤」可以点回去。"""
        if self._result_shown or self._packing or self.controller.is_busy:
            return False
        return (index + 1) < self._step

    def _on_step_hover(self, index: int, hovering: bool) -> None:
        self._hover_step = index + 1 if hovering else 0
        self._update_stepbar()

    def _on_step_click(self, index: int) -> None:
        if self._step_clickable(index):
            self._show_step(index + 1)

    # ==================================================================
    # 步骤切换
    # ==================================================================

    def _ensure_step(self, step: int) -> tk.Frame:
        frame = self._step_frames.get(step)
        if frame is not None:
            return frame
        builder = getattr(self, f"_build_step_{step}")
        frame = builder()
        frame.grid(row=0, column=0, sticky="nsew")
        self._step_frames[step] = frame
        return frame

    def _show_step(self, step: int) -> None:
        if self._result_shown:
            return
        self._step = max(1, min(5, int(step)))
        for frame in self._step_frames.values():
            frame.grid_remove()
        frame = self._ensure_step(self._step)
        frame.grid(row=0, column=0, sticky="nsew")
        title = STEPS[self._step - 1][1]
        self._update_stepbar()
        self._on_enter_step(self._step)
        self._apply_footer()
        try:
            self.app.set_status(f"打包向导：第 {self._step} / 5 步 · {title}")
        except Exception:  # noqa: BLE001 - 状态栏只是提示
            pass

    def _on_enter_step(self, step: int) -> None:
        if step == 1:
            self._refresh_step1()
        elif step == 2:
            self._refresh_step2()
        elif step == 3:
            self._refresh_step3()
            self._focus_later(self._s3_id_entry)
        elif step == 4:
            self._refresh_step4()
            self.controller.start_validate()
            self._apply_footer()
        elif step == 5:
            self._reset_step5()

    # ==================================================================
    # 各步刷新
    # ==================================================================

    def _refresh_step1(self) -> None:
        controller = self.controller
        kind = controller.appearance_kind
        if kind == KIND_VOICE:
            self._s1_row.grid_remove()
            self._s1_alt_btn.grid_remove()
            self._s1_status.configure(text="✓ 这张卡不做外观", fg=theme.OK)
            self._s1_detail.configure(
                text="只打包语音、人格和台词；导入后沿用宿主 / 内置外观。"
            )
            self._s1_note.configure(text="")
            return

        self._s1_row.grid()
        self._s1_alt_btn.grid()
        if kind == KIND_MODEL3D:
            self._s1_pick_btn.configure(
                text="选择模型文件…", command=self._browse_model_file
            )
            self._s1_alt_btn.configure(
                text="选择文件夹…", command=self._browse_model_folder
            )
            empty_text = "还没有选择 3D 模型。"
            empty_detail = (
                "选 .pmx / .gltf / .glb 文件；也可以选模型所在文件夹。"
            )
        else:
            self._s1_pick_btn.configure(
                text="选择文件夹…", command=self._browse_appearance
            )
            self._s1_alt_btn.configure(
                text="重新识别", command=self._rescan_appearance
            )
            empty_text = "还没有选择 Live2D 模型。"
            empty_detail = (
                "选含 .model3.json 的文件夹；也可以把路径粘贴到上面后点「重新识别」。"
            )

        appearance = controller.appearance
        src = controller.src_var.get().strip()
        error = controller.appearance_error
        if not appearance:
            if src and error:
                self._s1_status.configure(text="✖ " + error, fg=theme.ERROR)
                self._s1_detail.configure(text=empty_detail)
            else:
                self._s1_status.configure(text=empty_text, fg=theme.TEXT_SUB)
                self._s1_detail.configure(text=empty_detail)
            self._s1_note.configure(text="")
            return

        notes: list[str] = []
        if kind == KIND_LIVE2D:
            stats = appearance.get("stats") or {}
            if stats.get("error"):
                self._s1_status.configure(text="✖ 模型清单无法解析", fg=theme.ERROR)
                self._s1_detail.configure(text=str(stats["error"]))
            else:
                self._s1_status.configure(
                    text=f"✓ 已识别模型入口：{appearance.get('label') or appearance.get('entry')}",
                    fg=theme.OK,
                )
                summary = (
                    f"贴图 {stats.get('textures', 0)} 张 · 动作 {stats.get('motions', 0)} 组 · "
                    f"目录 {human_bytes(stats.get('size') or 0)}"
                )
                missing = stats.get("missing") or []
                if missing:
                    summary += f" · ⚠ 缺 {len(missing)} 个贴图文件（{missing[0]} 等）"
                self._s1_detail.configure(text=summary)
            notes.append("模型会一起打进卡，导入后直接可用。")
        else:
            name = appearance.get("name") or "模型"
            model_type = (
                "PMX 模型" if appearance.get("model_type") == "pmx" else "glTF 模型"
            )
            self._s1_status.configure(text=f"✓ 已识别 3D 模型：{name}", fg=theme.OK)
            detail = f"{model_type} · 文件 {human_bytes(appearance.get('size') or 0)}"
            brief = self._preview_brief()
            if brief:
                detail += " · " + brief
            self._s1_detail.configure(text=detail)
            notes.append("模型引用的贴图会一起打包，源模型文件不会被改动。")

        voice = controller.voice
        if voice and voice.get("auto"):
            notes.append("检测到同目录的 vits/，第 2 步会自动使用。")
        extra = controller.optional_files()
        if extra:
            names = []
            if extra.get("persona"):
                names.append("persona.txt")
            if extra.get("lines"):
                names.append("lines.json")
            if names:
                notes.append("会自动带上：" + "、".join(names))
        self._s1_note.configure(text="\n".join(notes))

    def _refresh_step2(self) -> None:
        voice = self.controller.voice
        auto_source = self.controller.auto_voice_source()
        if not voice:
            self._s2_status.configure(text="还没有选择语音包目录。", fg=theme.TEXT_SUB)
            if self.controller.appearance_kind == KIND_VOICE:
                self._s2_detail.configure(
                    text="语音包里有 meta.json 和两个 .ms 文件；选含 vits/ 的上一层目录也认。"
                )
            else:
                self._s2_detail.configure(
                    text="第 1 步选的是素材根目录时，这里会自动带上 vits/。"
                )
            self._s2_guide_box.grid_remove()
            self._s2_auto_btn.grid_remove()
            return
        if voice.get("ok"):
            auto = bool(voice.get("auto"))
            suffix = "（自动取自第 1 步目录）" if auto else ""
            self._s2_status.configure(
                text=f"✓ 语音包已就绪：{voice.get('root')}{suffix}", fg=theme.OK
            )
            sample = voice.get("sample_rate") or 0
            speakers = voice.get("speakers") or 0
            g2p = "G2P 数据齐全" if voice.get("g2p") else "G2P 数据缺失（发音质量下降）"
            self._s2_detail.configure(
                text=(
                    f"采样率 {sample or '—'} Hz · {speakers or '—'} 个说话人 · "
                    f"模型 {human_bytes(voice.get('size') or 0)} · {g2p}"
                )
            )
            self._s2_guide_box.grid_remove()
            if auto_source and not auto:
                self._s2_auto_btn.grid()
            else:
                self._s2_auto_btn.grid_remove()
            return

        missing = voice.get("missing") or []
        kind = voice.get("kind")
        self._s2_status.configure(
            text="✖ 语音包还不完整" + (f"，缺：{'、'.join(missing)}" if missing else ""),
            fg=theme.ERROR,
        )
        pth = voice.get("pth") or []
        if pth:
            listed = "、".join(pth)
            self._s2_detail.configure(text=f"这个目录里发现 PyTorch 模型：{listed}")
            self._s2_guide.configure(text=_PTH_GUIDE)
            self._s2_guide_box.grid()
        elif kind == "empty" or not missing:
            self._s2_detail.configure(text=_EMPTY_GUIDE)
            self._s2_guide.configure(
                text="语音包目录要么直接含 meta.json 和两个 .ms，要么含一层 vits/。"
            )
            self._s2_guide_box.grid()
        else:
            self._s2_detail.configure(
                text="语音包需要有 meta.json + text2dur.ms + mel2wav.ms 三个文件。"
            )
            self._s2_guide.configure(
                text="缺的这几个文件由转换工具生成；如果是社区 .pth 模型，看转换工具说明。"
            )
            self._s2_guide_box.grid()
        if auto_source:
            self._s2_auto_btn.grid()
        else:
            self._s2_auto_btn.grid_remove()

    def _refresh_step3(self) -> None:
        self._refresh_id()
        controller = self.controller
        default_name = ""
        if controller.appearance or controller.voice:
            default_name = controller.default_card_name()
        if default_name and default_name != "card":
            self._s3_name_hint.configure(
                text=f"可留空：留空时用「{default_name}」。"
            )
        else:
            self._s3_name_hint.configure(text="可留空；选好素材后会自动起一个名字。")
        extra = self.controller.optional_files()
        found = []
        if extra.get("persona"):
            found.append("persona.txt")
        if extra.get("lines"):
            found.append("lines.json")
        if found:
            self._s3_optional.configure(
                text="可选素材：会自动带上 " + "、".join(found)
            )
        else:
            self._s3_optional.configure(
                text="可选素材：没有找到 persona.txt / lines.json（不影响打包）。"
            )

    def _refresh_id(self) -> None:
        problem = self.controller.id_problem()
        entry = getattr(self, "_s3_id_entry", None)
        if entry is None:
            return
        entry.set_invalid(bool(problem))
        if problem:
            self._s3_id_error.configure(text=f"✖ {problem}", fg=theme.ERROR)
        else:
            self._s3_id_error.configure(
                text="ID 合法（会作为安装目录名，只能是小写 ASCII）", fg=theme.TEXT_SUB
            )

    def _refresh_step4(self) -> None:
        controller = self.controller
        kind = controller.appearance_kind
        appearance = controller.appearance or {}
        voice = controller.voice or {}
        voice_text = voice.get("selected") or voice.get("root") or "—"
        if kind == KIND_VOICE:
            source_text = f"检查对象：语音 {voice_text}（这张卡不做外观）"
        elif kind == KIND_MODEL3D:
            model_name = appearance.get("name") or appearance.get("selected") or "—"
            source_text = f"检查对象：3D 模型 {model_name} + 语音 {voice_text}"
        else:
            source_text = (
                f"检查对象：Live2D 模型 {appearance.get('selected') or '—'} + 语音 {voice_text}"
            )
        self._s4_source.configure(text=source_text)
        preview_text = self._preview_brief(coverage=True)
        if preview_text:
            self._s4_model.configure(text="模型概况：" + preview_text)
            self._s4_model.grid()
        else:
            self._s4_model.configure(text="")
            self._s4_model.grid_remove()
        self._refresh_binding()
        if self._s4_issues is None:
            return
        if controller.is_busy:
            self._set_s4_language(None)
            self._s4_issues.set_busy("正在检查素材…")
            self._set_s4_note("正在把素材整理到临时目录并检查，完成后这里会显示结果。")
            self._s3_report_token = None
            return
        report = controller.dir_report
        if report is None:
            self._set_s4_language(None)
            if controller.prepare_error:
                self._s4_issues.set_guide_text(
                    "准备素材失败：\n\n" + controller.prepare_error
                )
                self._set_s4_note("✖ 准备素材失败：" + controller.prepare_error, theme.ERROR)
            else:
                self._s4_issues.set_guide_text(
                    "还没有校验结果。点「重新检查」重试；如果一直停在这里，回第 1 / 2 步检查目录。"
                )
                self._set_s4_note("等待检查结果…")
            self._s3_report_token = None
            return
        if id(report) != self._s3_report_token:
            self._s4_issues.set_report(report)
            self._s3_report_token = id(report)
        self._set_s4_language(report.get("language"))
        counts = controller.issues.counts()
        errors = counts.get("error", 0)
        warnings = counts.get("warning", 0)
        if errors:
            self._set_s4_note("点「上一步」回去修改，改完点「重新检查」。")
        elif warnings:
            self._set_s4_note("提醒不影响导入，可以直接继续。")
        else:
            self._set_s4_note("")

    def _set_s4_note(self, text: str, fg: str | None = None) -> None:
        """结论卡下面那行小字（进度 / 指引）：有内容才占位置。"""
        label = getattr(self, "_s4_note", None)
        if label is None:
            return
        try:
            if text:
                label.configure(text=text, fg=fg or theme.TEXT_SUB)
                if not label.winfo_manager():
                    label.grid()
            else:
                label.configure(text="")
                label.grid_remove()
        except tk.TclError:
            pass

    def _set_s4_language(self, language) -> None:
        """显示 / 隐藏第 4 步的语言行（文案与级别全部来自报告里的 language 段）。"""
        text, level = _language_line(language)
        if not text:
            self._s4_language.configure(text="")
            self._s4_language.grid_remove()
            return
        color = {"warn": theme.WARN, "error": theme.ERROR}.get(level, theme.TEXT_SUB)
        self._s4_language.configure(text=text, fg=color)
        self._s4_language.grid()

    def _preview_brief(self, *, coverage: bool = False) -> str:
        preview = self.controller.model_preview
        if not isinstance(preview, dict):
            return ""
        brief = _counts_brief(preview.get("counts"))
        decoded = preview.get("bytesDecoded")
        if (
            isinstance(decoded, (int, float))
            and not isinstance(decoded, bool)
            and decoded > 0
        ):
            extra = "贴图解码后 " + human_bytes(decoded)
            brief = f"{brief} · {extra}" if brief else extra
        if coverage:
            info = preview.get("coverage")
            if isinstance(info, dict):
                parts = []
                key_bones = info.get("keyBones")
                if isinstance(key_bones, str) and key_bones:
                    parts.append(f"关键骨 {key_bones}")
                for key, label in (("blink", "眨眼"), ("mouth", "口型"), ("blush", "脸红")):
                    value = info.get(key)
                    if isinstance(value, bool):
                        parts.append(f"{label} {'可用' if value else '未解析'}")
                if parts:
                    extra = "动作覆盖：" + " · ".join(parts)
                    brief = f"{brief} · {extra}" if brief else extra
        return brief

    # ---- 第 4 步：Live2D 模型绑定（可选折叠区） ------------------------

    def _binding_status(self) -> str:
        controller = self.controller
        candidates = controller.match_candidates()
        selected = controller.match_selected
        if selected:
            candidate = next(
                (item for item in candidates if item.get("modelId") == selected), None
            )
            confidence = CONFIDENCE_LABELS.get((candidate or {}).get("confidence"), "")
            return f"已匹配 {selected}（{confidence}）" if confidence else f"已匹配 {selected}"
        if controller.library_pending():
            return "正在匹配…"
        if not controller.library_applied:
            return "没有绑定"
        if controller.is_busy and not controller.match_ran:
            return "正在匹配…"
        if controller.match_ran:
            if not candidates:
                return "没有可信匹配"
            return f"有 {len(candidates)} 个候选，点开选择"
        return "没有绑定"

    def _refresh_binding(self) -> None:
        fold = self._s4_fold
        if fold is None:
            return
        controller = self.controller
        status = self._binding_status()
        if controller.match_selected:
            status_fg = theme.ACCENT
        elif status.startswith("有 "):
            status_fg = theme.INFO
        else:
            status_fg = theme.TEXT_SUB
        fold.set_status(status, status_fg)
        summary_label = self._s4_bind_summary
        listbox = self._s4_bind_list
        unbind = self._s4_unbind_btn
        if summary_label is None or listbox is None or unbind is None:
            return

        candidates = controller.match_candidates()
        selected = controller.match_selected
        busy = controller.is_busy or self._packing
        library = controller.library_applied
        if controller.library_pending():
            summary = "正在应用模型库目录…"
            summary_fg = theme.TEXT_SUB
        elif not library:
            summary = "选了 Live2D 模型库目录后会自动匹配；不绑定也能直接打包。"
            summary_fg = theme.TEXT_SUB
        elif controller.match_error():
            summary = controller.match_error()
            summary_fg = theme.TEXT_SUB
        elif busy and not candidates:
            summary = "正在匹配…"
            summary_fg = theme.TEXT_SUB
        elif not candidates:
            summary = "没有可信匹配；不影响打包，继续即可。"
            summary_fg = theme.TEXT_SUB
        elif selected:
            candidate = next(
                (item for item in candidates if item.get("modelId") == selected), None
            )
            confidence = CONFIDENCE_LABELS.get((candidate or {}).get("confidence"), "")
            prefix = "已选" if controller.match_source == "user" else "已自动选中"
            text = f"{prefix} {selected}"
            if confidence:
                text += f"（{confidence}）"
            text += "；可以改选，或点「不绑定」取消。"
            summary = text
            summary_fg = theme.TEXT_SUB
        else:
            summary = f"有 {len(candidates)} 个候选，请在下面选一个（不选也能直接打包）。"
            if len(candidates) > 5:
                summary += "列表可用滚轮 / 方向键滚动。"
            summary_fg = theme.TEXT_SUB
        summary_label.configure(text=summary, fg=summary_fg)

        try:
            listbox.configure(state="normal")
            listbox.delete(0, "end")
        except tk.TclError:
            return
        if candidates:
            for item in candidates:
                confidence = CONFIDENCE_LABELS.get(item.get("confidence"), "可信度低")
                line = (
                    f"{item.get('modelId')}  ·  分数 {item.get('score')}  ·  "
                    f"{confidence}  ·  依据：{describe_basis(item.get('basis'))}"
                )
                listbox.insert("end", line)
            listbox.configure(height=min(5, max(1, len(candidates))))
            listbox.grid()
            index = next(
                (
                    i
                    for i, item in enumerate(candidates)
                    if item.get("modelId") == selected
                ),
                None,
            )
            if index is not None:
                listbox.selection_set(index)
                listbox.see(index)
            else:
                listbox.selection_clear(0, "end")
        else:
            listbox.grid_remove()
        try:
            listbox.configure(state="disabled" if busy else "normal")
        except tk.TclError:
            pass
        if selected and not busy:
            unbind.pack()
        else:
            unbind.pack_forget()

    def _reset_step5(self) -> None:
        """每次进第 5 步都从「准备就绪」开始，不残留上一轮取消/失败的进度文案。"""
        self._packing = False
        self._failed = False
        self._post_validate = False
        try:
            self._s5_error.grid_remove()
        except tk.TclError:
            pass
        self._s5_progress.set_progress(0, 100)
        self._s5_pct.configure(text="0%")
        self._s5_info.configure(text="准备就绪：点右下角「开始打包」。")
        self._s5_cancel_btn.state(["disabled"])
        self._refresh_step5_summary()
        self._refresh_output_note()

    def _refresh_step5_summary(self) -> None:
        controller = self.controller
        kind = controller.appearance_kind
        appearance = controller.appearance or {}
        voice = controller.voice or {}
        if kind == KIND_VOICE:
            src_text = "不做外观"
        elif kind == KIND_MODEL3D:
            model = appearance.get("name") or appearance.get("selected") or "—"
            size = appearance.get("size") or 0
            src_text = f"3D 模型：{model}" + (f"（{human_bytes(size)}）" if size else "")
        else:
            src_text = appearance.get("selected") or "—"
        self._s5_summary["src"].configure(text=src_text)
        self._s5_summary["voice"].configure(
            text=voice.get("selected") or voice.get("root") or "—"
        )
        card_id = controller.id_var.get().strip() or "—"
        name = controller.name_var.get().strip()
        if name:
            card_id = f"{card_id}（{name}）"
        self._s5_summary["id"].configure(text=card_id)
        if "binding" in self._s5_summary:
            selected = controller.match_selected
            if selected:
                candidates = controller.match_candidates()
                candidate = next(
                    (item for item in candidates if item.get("modelId") == selected), None
                )
                confidence = CONFIDENCE_LABELS.get((candidate or {}).get("confidence"), "")
                text = selected + (f"（{confidence}）" if confidence else "")
            elif controller.library_applied:
                text = "没有绑定"
            else:
                text = "不绑定"
            self._s5_summary["binding"].configure(text=text)

    def _refresh_output_note(self) -> None:
        blocking, text, kind = self.controller.output_problem()
        if blocking:
            self._s5_out_note.configure(text=f"✖ {text}", fg=theme.ERROR)
        elif text:
            self._s5_out_note.configure(text=f"ⓘ {text}", fg=theme.INFO)
        else:
            self._s5_out_note.configure(text="ⓘ 路径可用。", fg=theme.TEXT_SUB)
        if kind == "missing_dir":
            self._s5_create_btn.grid()
            self._s5_restore_btn.grid_configure(padx=(theme.px(12), 0))
        else:
            self._s5_create_btn.grid_remove()
            self._s5_restore_btn.grid_configure(padx=0)
        self._s5_created.configure(text="")

    # ==================================================================
    # 门禁 / 导航
    # ==================================================================

    def _gate(self, step: int) -> tuple[bool, str, str]:
        """返回 (能否继续, 不能继续的原因, 原因级别)。"""
        controller = self.controller
        if step == 1:
            problem = controller.appearance_problem()
            if problem:
                return False, problem, "error"
            return True, "", ""
        if step == 2:
            voice = controller.voice
            if not voice:
                reason = "请选择语音包目录"
                if controller.appearance_kind != KIND_VOICE:
                    reason += "（或让第 1 步的目录带上 vits/）"
                return False, reason, "error"
            if not voice.get("ok"):
                missing = "、".join(voice.get("missing") or [])
                if missing:
                    return False, f"语音包缺文件：{missing}", "error"
                return False, "语音包不可用：需要 meta.json + text2dur.ms + mel2wav.ms", "error"
            return True, "", ""
        if step == 3:
            problem = controller.id_problem()
            if problem:
                return False, problem, "error"
            return True, "", ""
        if step == 4:
            if controller.library_pending():
                return False, "正在应用模型库目录…", "dim"
            if controller.is_busy:
                return False, "正在组装 / 校验素材…", "dim"
            report = controller.dir_report
            if report is None:
                return False, controller.prepare_error or "还没有校验结果，点「重新检查」", "error"
            counts = controller.issues.counts()
            if counts.get("error"):
                return (
                    False,
                    f"有 {counts['error']} 个错误，必须修复后才能继续（可点「上一步」回去改）",
                    "error",
                )
            if report.get("ok") is False:
                return False, "校验未通过（ok=False）", "error"
            if report.get("importable") is False:
                return False, "产物不会被导入（importable=False）", "error"
            return True, "", ""
        if step == 5:
            if self._packing:
                return False, "正在打包：内容区可以「取消打包」", "dim"
            if self._failed:
                return True, "", ""
            reason = controller.blocking_reason()
            if reason:
                return False, reason, "error"
            return True, "", ""
        return True, "", ""

    def _apply_footer(self) -> None:
        if self._result_shown or self._footer is None:
            return
        step = self._step
        enabled, reason, level = self._gate(step)
        busy = self.controller.is_busy

        prev_enabled = step > 1 and not self._packing and not busy
        self._prev_btn.state(["!disabled"] if prev_enabled else ["disabled"])

        if step == 5:
            text = "打包中…" if self._packing else ("重试" if self._failed else "开始打包")
        else:
            text = "下一步"
        self._next_btn.configure(text=text)
        self._next_btn.state(
            ["!disabled"] if (enabled and not self._packing) else ["disabled"]
        )

        if enabled or not reason:
            self._hint_label.configure(text="", fg=theme.TEXT_DIM)
        else:
            color = {"error": theme.ERROR, "warn": theme.WARN}.get(level, theme.TEXT_DIM)
            self._hint_label.configure(text=reason, fg=color)
        self._update_stepbar()

    def _on_next(self) -> None:
        if self._result_shown:
            self._finish()
            return
        if self._packing:
            return
        enabled, _reason, _level = self._gate(self._step)
        if not enabled:
            return
        if self._step < 5:
            self._show_step(self._step + 1)
        else:
            self.controller.start_pack()
            self._apply_footer()

    def _on_prev(self) -> None:
        if self._packing or self._result_shown or self.controller.is_busy:
            return
        if self._step > 1:
            self._show_step(self._step - 1)

    def _on_cancel(self) -> None:
        self.close()

    def _on_escape(self) -> None:
        self.close()

    def _on_enter_key(self) -> None:
        if self._result_shown:
            self._finish()
            return
        if self._packing:
            return
        self._on_next()

    def _bind_keys(self) -> None:
        self.bind("<Escape>", lambda _e: self._on_escape())
        self.bind("<Return>", lambda _e: self._on_enter_key())
        self.bind("<KP_Enter>", lambda _e: self._on_enter_key())

    # ==================================================================
    # 第 1 / 2 步的小动作
    # ==================================================================

    def _browse_appearance(self) -> None:
        current = self.controller.src_var.get().strip()
        if current:
            p = Path(current)
            initial = str(p if p.is_dir() else p.parent)
        else:
            initial = str(Path.home())
        path = filedialog.askdirectory(
            title="选择 Live2D 模型文件夹（里面有 .model3.json）",
            initialdir=initial,
            mustexist=True,
            parent=self,
        )
        if path:
            self._select_appearance(path)

    def _browse_model_file(self) -> None:
        current = self.controller.src_var.get().strip()
        if current:
            p = Path(current)
            initial = str(p if p.is_dir() else p.parent)
        else:
            initial = str(Path.home())
        path = filedialog.askopenfilename(
            title="选择 3D 模型文件（.pmx / .gltf / .glb）",
            initialdir=initial,
            filetypes=[
                ("3D 模型", "*.pmx *.gltf *.glb"),
                ("PMX 模型", "*.pmx"),
                ("glTF / GLB 模型", "*.gltf *.glb"),
                ("所有文件", "*.*"),
            ],
            parent=self,
        )
        if path:
            self._select_appearance(path)

    def _browse_model_folder(self) -> None:
        current = self.controller.src_var.get().strip()
        if current:
            p = Path(current)
            initial = str(p if p.is_dir() else p.parent)
        else:
            initial = str(Path.home())
        path = filedialog.askdirectory(
            title="选择 3D 模型所在文件夹（里面含 .pmx / .gltf）",
            initialdir=initial,
            mustexist=True,
            parent=self,
        )
        if path:
            self._select_appearance(path)

    def _rescan_appearance(self) -> None:
        path = self.controller.src_var.get().strip()
        if not path:
            if self.controller.appearance_kind == KIND_MODEL3D:
                self._browse_model_file()
            else:
                self._browse_appearance()
            return
        self._select_appearance(path)

    def _select_appearance(self, path: str) -> str:
        controller = self.controller
        kind = controller.appearance_kind
        if kind == KIND_VOICE:
            return "ignored"
        if kind == KIND_MODEL3D:
            status, _message = controller.select_model3d_path(path)
            self._refresh_step1()
            self._apply_footer()
            return status
        candidates = controller.look_appearance(path)
        if not candidates:
            controller.fail_appearance(
                path, f"在「{path}」及其上下各一层都没有找到 *.model3.json"
            )
            self._refresh_step1()
            self._apply_footer()
            return "not_found"
        if len(candidates) == 1:
            controller.apply_appearance(candidates[0])
            self._refresh_step1()
            self._apply_footer()
            return "applied"
        self._open_model_chooser(candidates)
        return "chooser"

    def _open_model_chooser(self, candidates: list[dict]) -> None:
        if self._chooser is not None:
            try:
                self._chooser.close()
            except tk.TclError:
                pass
        self._chooser = ModelChooser(self, candidates, on_pick=self._on_model_picked)

    def _on_model_picked(self, candidate: dict) -> None:
        self._chooser = None
        self.controller.apply_appearance(candidate)
        self._refresh_step1()
        self._apply_footer()

    # ---- 第 4 步：Live2D 模型库 / 绑定 ---------------------------------

    def _browse_library(self) -> None:
        current = self.controller.library_var.get().strip()
        initial = current if current and os.path.isdir(current) else str(Path.home())
        path = filedialog.askdirectory(
            title="选择 Live2D 模型库目录（里面是各个模型文件夹）",
            initialdir=initial,
            mustexist=True,
            parent=self,
        )
        if path:
            self._select_library(path)

    def _select_library(self, path: str) -> None:
        value = str(path or "").strip()
        new_value = os.path.normpath(value) if value else ""
        controller = self.controller
        if new_value == controller.library_applied:
            if controller.library_applied and not controller.is_busy:
                controller.revalidate()
        else:
            controller.set_library(new_value)
            if self._step == 4 and not controller.is_busy:
                controller.revalidate()
        if self._s4_fold is not None:
            self._s4_fold.set_open(True)
        self._refresh_step4()
        self._apply_footer()

    def _rescan_library(self) -> None:
        path = self.controller.library_var.get().strip()
        if not path:
            self._browse_library()
            return
        self._select_library(path)

    def _on_library_focus_out(self, _event=None) -> None:
        value = self.controller.library_var.get().strip()
        normalized = os.path.normpath(value) if value else ""
        if normalized != self.controller.library_applied:
            self._select_library(value)

    def _on_binding_pick(self, _event=None) -> None:
        if self._s4_bind_list is None:
            return
        if self.controller.is_busy or self._packing:
            return
        selection = self._s4_bind_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        candidates = self.controller.match_candidates()
        if not (0 <= index < len(candidates)):
            return
        model_id = str(candidates[index].get("modelId") or "")
        if not model_id:
            return
        if (
            model_id == self.controller.match_selected
            and self.controller.match_choice == model_id
        ):
            return
        self.controller.select_live2d_model(model_id)
        self._refresh_step4()
        self._apply_footer()

    def _clear_binding(self) -> None:
        if self.controller.is_busy or self._packing:
            return
        if not self.controller.match_selected and self.controller.match_choice == "":
            return
        self.controller.select_live2d_model("")
        self._refresh_step4()
        self._apply_footer()

    def _browse_voice(self) -> None:
        current = self.controller.voice_var.get().strip()
        path = filedialog.askdirectory(
            title="选择语音包文件夹（vits/ 或含 meta.json 的目录）",
            initialdir=current or str(Path.home()),
            mustexist=True,
            parent=self,
        )
        if path:
            self._select_voice(path)

    def _rescan_voice(self) -> None:
        path = self.controller.voice_var.get().strip()
        if not path:
            self._browse_voice()
            return
        self._select_voice(path)

    def _select_voice(self, folder: str) -> dict:
        scan = self.controller.look_voice(folder)
        self.controller.apply_voice(folder, scan)
        self._refresh_step2()
        self._apply_footer()
        return scan

    def _use_auto_voice(self) -> None:
        self.controller.use_auto_voice()
        self._refresh_step2()
        self._apply_footer()

    def _revalidate_material(self) -> None:
        self.controller.revalidate()
        self._refresh_step4()
        self._apply_footer()

    def _choose_output(self) -> None:
        current = self.controller.out_var.get().strip() or self.controller.default_output_path()
        if current:
            initial_dir = str(Path(current).parent)
            initial_file = Path(current).name
        else:
            initial_dir = str(Path.home())
            initial_file = "card.lcard"
        path = filedialog.asksaveasfilename(
            title="另存为 .lcard",
            defaultextension=".lcard",
            filetypes=[("角色卡", "*.lcard"), ("所有文件", "*.*")],
            initialdir=initial_dir,
            initialfile=initial_file,
            parent=self,
        )
        if path:
            self.controller.set_output(os.path.normpath(path), auto=False)
            self._refresh_output_note()
            self._apply_footer()

    def _create_output_dir(self) -> None:
        ok, message = self.controller.create_output_dir()
        self._s5_created.configure(
            text=("✓ " if ok else "✖ ") + message, fg=theme.OK if ok else theme.ERROR
        )
        self._refresh_output_note()
        self._apply_footer()

    def _restore_default_output(self) -> None:
        value = self.controller.default_output_path()
        if not value:
            return
        self.controller.set_output(value, auto=True)
        self._refresh_output_note()
        self._apply_footer()

    # ==================================================================
    # 控制器事件（PackTab._notify 调用）
    # ==================================================================

    def on_material_changed(self) -> None:
        if 1 in self._step_frames:
            self._refresh_step1()
        if 2 in self._step_frames:
            self._refresh_step2()
        if 3 in self._step_frames:
            self._refresh_step3()
        if 4 in self._step_frames:
            self._refresh_step4()
        if 5 in self._step_frames:
            self._refresh_step5_summary()
            self._refresh_output_note()
        self._apply_footer()

    def on_prepare_busy(self, busy: bool) -> None:
        if 4 in self._step_frames:
            self._refresh_step4()
        self._apply_footer()

    def on_prepare_progress(self, done, total, current) -> None:
        if self._step != 4:
            return
        try:
            done_i = int(done)
            total_i = max(1, int(total))
        except (TypeError, ValueError):
            return
        pct = min(100.0, max(0.0, done_i * 100.0 / total_i))
        self._set_s4_note(
            f"正在准备素材：{human_bytes(done_i)} / {human_bytes(total_i)} · "
            f"当前：{current}"
        )
        self._s4_issues.set_busy(f"正在检查素材… {pct:.0f}%")

    def on_prepare_done(self, report) -> None:
        if 4 in self._step_frames:
            self._refresh_step4()
        self._apply_footer()

    def on_prepare_error(self, message: str) -> None:
        if 4 in self._step_frames:
            self._refresh_step4()
        self._apply_footer()

    def on_prepare_cancelled(self) -> None:
        if 4 in self._step_frames:
            self._refresh_step4()
        self._apply_footer()

    def on_pack_started(self) -> None:
        self._packing = True
        self._failed = False
        self._post_validate = False
        if 5 in self._step_frames:
            self._s5_error.grid_remove()
            self._s5_progress.set_progress(0, 100)
            self._s5_pct.configure(text="0%")
            self._s5_info.configure(text="正在准备打包…")
        self._apply_footer()

    def on_pack_progress(self, done, total, current) -> None:
        if 5 not in self._step_frames:
            return
        try:
            done_i = int(done)
            total_i = max(1, int(total))
        except (TypeError, ValueError):
            return
        pct = min(100.0, max(0.0, done_i * 100.0 / total_i))
        self._s5_progress.set_progress(min(done_i, total_i), total_i)
        self._s5_pct.configure(text=f"{pct:.0f}%")
        self._s5_info.configure(
            text=f"已完成 {human_bytes(done_i)} / {human_bytes(total_i)} · 当前：{current}"
        )

    def on_pack_post_validate(self) -> None:
        self._post_validate = True
        if 5 in self._step_frames:
            self._s5_progress.set_progress(100, 100)
            self._s5_pct.configure(text="100%")
            self._s5_info.configure(text="打包完成，正在重新校验产物…")
        self._apply_footer()

    def on_cancel_state(self, enabled: bool) -> None:
        if 5 in self._step_frames:
            self._s5_cancel_btn.state(["!disabled"] if enabled else ["disabled"])

    def on_pack_cancelling(self) -> None:
        if 5 in self._step_frames:
            self._s5_info.configure(text="正在取消…（等核心引擎处理完当前文件）")
            self._s5_cancel_btn.state(["disabled"])

    def on_pack_cancelled(self, leftover: str) -> None:
        self._packing = False
        self._post_validate = False
        self._failed = False
        if 5 in self._step_frames:
            self._s5_progress.set_progress(0, 100)
            self._s5_pct.configure(text="—")
            if leftover:
                text = f"已取消打包：可能留下不完整文件，建议删除 {leftover}"
            else:
                text = "已取消打包（未生成产物文件），可以重新点「开始打包」。"
            self._s5_info.configure(text=text)
            self._s5_cancel_btn.state(["disabled"])
        self._apply_footer()

    def on_pack_failed(self, message: str, report=None) -> None:
        self._packing = False
        self._post_validate = False
        self._failed = True
        if 5 in self._step_frames:
            self._s5_progress.set_progress(0, 100)
            self._s5_pct.configure(text="—")
            self._s5_info.configure(text="没有生成新的产物。")
            self._s5_error.configure(
                text=(
                    f"✖ 打包失败：{message}\n"
                    "可以点「重试」，或点「上一步」换输出位置后重新打包。"
                )
            )
            self._s5_error.grid()
            self._s5_cancel_btn.state(["disabled"])
        self._apply_footer()

    def on_pack_result(self, result, report, out_path: str, validate_error: str = "") -> None:
        self._packing = False
        self._post_validate = False
        self._failed = False
        self._pending_result = (result, report, out_path, validate_error)
        if 5 in self._step_frames:
            self._s5_progress.set_progress(100, 100)
            self._s5_pct.configure(text="100%")
            self._s5_info.configure(text="✓ 已完成：正在整理结果…")
        self._apply_footer()
        if self._result_after is not None:
            try:
                self.after_cancel(self._result_after)
            except (tk.TclError, ValueError):
                pass
        self._result_after = self.after(RESULT_PAUSE_MS, self._show_pending_result)

    def _show_pending_result(self) -> None:
        self._result_after = None
        if self._pending_result is None:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        result, report, out_path, validate_error = self._pending_result
        self._pending_result = None
        self._show_result(result, report, out_path, validate_error)

    # ==================================================================
    # 结果页
    # ==================================================================

    def _show_result(self, result, report, out_path: str, validate_error: str) -> None:
        if self._result_shown:
            return
        self._result_shown = True
        self._step = 5

        issues = []
        if isinstance(report, dict):
            issues = [item for item in (report.get("issues") or []) if isinstance(item, dict)]
        errors = [item for item in issues if str(item.get("level")) == "error"]
        warnings = [item for item in issues if str(item.get("level")) == "warning"]

        if validate_error:
            mark, color, variant = "⚠", theme.WARN, "warning"
            headline = "产物已生成，但自动复校时出错（不是素材问题）。"
        elif errors:
            mark, color, variant = "✖", theme.ERROR, "error"
            headline = _RESULT_HINTS["error"].format(n=len(errors))
        elif warnings:
            mark, color, variant = "✓", theme.WARN, "warning"
            headline = _RESULT_HINTS["warning"].format(n=len(warnings))
        else:
            mark, color, variant = "✓", theme.OK, "success"
            headline = _RESULT_HINTS["success"]

        for frame in self._step_frames.values():
            frame.grid_remove()
        self._footer.grid_remove()
        self._update_stepbar()

        frame = tk.Frame(self._content, bg=theme.PANEL)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(4, weight=1)

        head = tk.Frame(frame, bg=theme.PANEL)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(
            head, text=mark, bg=theme.PANEL, fg=color, font=theme.H1
        ).pack(side="left", anchor="n")
        title = "打包成功" if variant != "error" else "打包完成（校验未通过）"
        tk.Label(
            head, text=title, bg=theme.PANEL, fg=theme.TEXT, font=theme.H1, anchor="w"
        ).pack(side="left", padx=(theme.px(10), 0))
        tk.Label(
            frame, text=headline, bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.BODY,
            anchor="w", justify="left", wraplength=theme.px(_WRAP),
        ).grid(row=1, column=0, sticky="ew", pady=(theme.px(8), 0))

        # 产物信息卡：路径一整行，大小 / 条目数并排成两个关键数字
        card = self._sub_card(frame, pad=(16, 12))
        card.grid(row=2, column=0, sticky="ew", pady=(theme.px(14), 0))
        detail = card.body
        detail.grid_columnconfigure(0, minsize=theme.px(96))
        detail.grid_columnconfigure(1, weight=1)
        tk.Label(
            detail, text="产物路径", bg=theme.PANEL_2, fg=theme.TEXT_DIM,
            font=theme.SMALL, anchor="nw",
        ).grid(row=0, column=0, sticky="nw")
        tk.Label(
            detail, text=out_path or "—", bg=theme.PANEL_2, fg=theme.TEXT,
            font=theme.BODY, anchor="nw", justify="left", wraplength=theme.px(600),
        ).grid(row=0, column=1, sticky="ew", padx=(theme.px(14), 0))
        try:
            size = os.path.getsize(out_path) if out_path else 0
        except OSError:
            size = 0
        bytes_value = (result or {}).get("bytes") or size
        entries = (result or {}).get("entries")
        stats = tk.Frame(detail, bg=theme.PANEL_2)
        stats.grid(row=1, column=0, columnspan=2, sticky="w", pady=(theme.px(14), 0))
        for index, (caption, value) in enumerate(
            (
                ("文件大小", human_bytes(bytes_value)),
                ("条目数", f"{entries} 个" if entries else "—"),
            )
        ):
            box = tk.Frame(stats, bg=theme.PANEL_2)
            box.grid(row=0, column=index, sticky="w", padx=(0, theme.px(56)))
            tk.Label(
                box, text=value, bg=theme.PANEL_2, fg=theme.TEXT,
                font=theme.ui_font(13, bold=True), anchor="w",
            ).pack(anchor="w")
            tk.Label(
                box, text=caption, bg=theme.PANEL_2, fg=theme.TEXT_DIM,
                font=theme.SMALL, anchor="w",
            ).pack(anchor="w", pady=(theme.px(2), 0))
        bindings_path = getattr(self.controller, "bindings_path", "") or ""
        if bindings_path:
            tk.Label(
                detail, text="Live2D 绑定", bg=theme.PANEL_2, fg=theme.TEXT_DIM,
                font=theme.SMALL, anchor="nw",
            ).grid(row=2, column=0, sticky="nw", pady=(theme.px(12), 0))
            tk.Label(
                detail, text=bindings_path, bg=theme.PANEL_2, fg=theme.TEXT_SUB,
                font=theme.SMALL, anchor="nw", justify="left", wraplength=theme.px(600),
            ).grid(
                row=2, column=1, sticky="ew", padx=(theme.px(14), 0),
                pady=(theme.px(12), 0),
            )

        # 详情默认收起：模型概况 / 贴图 / 动作覆盖 / 绑定写入结果 / 校验预览都收在这里
        fold = widgets.Fold(
            frame, title="详情", surface=theme.PANEL, body_surface=theme.PANEL_2
        )
        self._result_fold = fold
        fold.grid(row=3, column=0, sticky="ew", pady=(theme.px(10), 0))
        body = fold.body
        body.grid_columnconfigure(0, weight=1)
        detail_row = 0
        report_json = (result or {}).get("report_json")
        summary_lines = self._report_summary_lines(report_json)
        if summary_lines:
            tk.Label(
                body, text="\n".join(summary_lines), bg=theme.PANEL_2, fg=theme.TEXT_SUB,
                font=theme.SMALL, anchor="w", justify="left", wraplength=theme.px(_WRAP - 30),
            ).grid(
                row=detail_row, column=0, sticky="ew",
                padx=theme.px(14), pady=(theme.px(10), 0),
            )
            detail_row += 1
        bindings_error = getattr(self.controller, "bindings_error", "") or ""
        if bindings_error:
            tk.Label(
                body, text="⚠ " + bindings_error, bg=theme.PANEL_2, fg=theme.WARN,
                font=theme.SMALL, anchor="w", justify="left", wraplength=theme.px(_WRAP - 30),
            ).grid(
                row=detail_row, column=0, sticky="ew",
                padx=theme.px(14), pady=(theme.px(8), 0),
            )
            detail_row += 1
        if issues:
            infos = [item for item in issues if str(item.get("level")) == "info"]
            tk.Label(
                body,
                text=(
                    f"校验：错误 {len(errors)} / 警告 {len(warnings)} / 提示 {len(infos)}"
                    "（完整列表见主窗口「体检」页）"
                ),
                bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
                anchor="w", justify="left", wraplength=theme.px(_WRAP - 30),
            ).grid(
                row=detail_row, column=0, sticky="ew",
                padx=theme.px(14), pady=(theme.px(8), 0),
            )
            detail_row += 1
        tk.Label(
            body,
            text="源素材没有改动；临时目录已清理，「体检」页已同步为这张卡。",
            bg=theme.PANEL_2, fg=theme.TEXT_DIM, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(_WRAP - 30),
        ).grid(
            row=detail_row, column=0, sticky="ew",
            padx=theme.px(14), pady=(theme.px(8), theme.px(10)),
        )

        actions = tk.Frame(frame, bg=theme.PANEL)
        actions.grid(row=5, column=0, sticky="ew", pady=(theme.px(16), 0))
        widgets.PrimaryButton(
            actions, text="打开所在文件夹", command=lambda: self._open_folder(out_path),
            height=42, padx=22,
        ).pack(side="left")
        widgets.GhostButton(
            actions, text="完成", command=self._finish, height=40, padx=24
        ).pack(side="right")

    @staticmethod
    def _report_summary_lines(report_json) -> list[str]:
        """把 report.json 的模型概况翻成中文行（counts / 贴图 / 动作覆盖）。"""
        if not isinstance(report_json, dict):
            return []
        lines: list[str] = []
        language_text, _language_level = _language_line(report_json.get("language"))
        if language_text:
            lines.append(language_text)
        counts = report_json.get("counts") if isinstance(report_json.get("counts"), dict) else {}
        brief = _counts_brief(counts)
        if brief:
            lines.append("模型概况：" + brief)
        textures = (
            report_json.get("textures") if isinstance(report_json.get("textures"), dict) else {}
        )
        parts: list[str] = []
        decoded = textures.get("bytesDecoded")
        if isinstance(decoded, (int, float)) and not isinstance(decoded, bool):
            parts.append("贴图解码后 " + human_bytes(decoded))
        used = textures.get("used")
        if isinstance(used, int) and not isinstance(used, bool):
            parts.append(f"使用 {used} 张")
        missing = textures.get("missing")
        if isinstance(missing, list) and missing:
            parts.append(f"缺失 {len(missing)} 张")
        oversize = textures.get("oversize")
        if isinstance(oversize, list) and oversize:
            parts.append(f"超尺寸 {len(oversize)} 张")
        if parts:
            lines.append("贴图：" + " · ".join(parts))
        coverage = (
            report_json.get("coverage") if isinstance(report_json.get("coverage"), dict) else {}
        )
        cover_parts: list[str] = []
        key_bones = coverage.get("keyBones")
        if isinstance(key_bones, str) and key_bones:
            cover_parts.append(f"关键骨 {key_bones}")
        for key, label in (("blink", "眨眼"), ("mouth", "口型"), ("blush", "脸红")):
            value = coverage.get(key)
            if isinstance(value, bool):
                cover_parts.append(f"{label} {'可用' if value else '未解析'}")
        if cover_parts:
            lines.append("动作覆盖：" + " · ".join(cover_parts))
        report_warnings = report_json.get("warnings")
        report_errors = report_json.get("errors")
        analysis_parts: list[str] = []
        if isinstance(report_warnings, list) and report_warnings:
            analysis_parts.append(f"提醒 {len(report_warnings)} 条")
        if isinstance(report_errors, list) and report_errors:
            analysis_parts.append(f"错误 {len(report_errors)} 条")
        if analysis_parts:
            lines.append("模型分析：" + " · ".join(analysis_parts))
        return lines

    def _open_folder(self, out_path: str) -> None:
        if out_path:
            open_path_folder(out_path)

    def _finish(self) -> None:
        self.close(force=True)

    # ==================================================================
    # 关闭
    # ==================================================================

    def close(self, *, force: bool = False) -> bool:
        if self._closing:
            return True
        busy = bool(self.controller.is_busy)
        if busy and not force and not getattr(self.app, "smoke", False):
            # 不用系统 messagebox：它由 Windows 画成白标题栏 + 灰底，会压在
            # 深色向导上（用户截图里的「白色横带 + 红叉」）。
            if not widgets.confirm(
                self,
                title="仍在处理",
                message=(
                    "正在组装 / 校验 / 打包，确定要关闭打包向导吗？\n"
                    "关闭会请求取消当前任务；中途取消可能留下不完整文件。"
                ),
                yes_text="关闭向导",
                no_text="继续等待",
            ):
                return False
        if self._result_after is not None:
            try:
                self.after_cancel(self._result_after)
            except (tk.TclError, ValueError):
                pass
            self._result_after = None
        self._closing = True
        self.controller.detach_wizard(self)
        try:
            self.controller.cancel_active()
        except Exception:  # noqa: BLE001
            import traceback

            traceback.print_exc()
        if not self.controller.is_busy:
            self.controller.discard_work_dir()
        self._release_traces()
        if self._chooser is not None:
            try:
                self._chooser.close()
            except tk.TclError:
                pass
            self._chooser = None
        # 只释放自己持有的 grab：全局 grab 不按窗口计数，乱释放会把别的窗口
        # 的 grab 也一起放掉（用户实测的「点了没反应」）。
        try:
            if self.grab_current() is self:
                self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        return True

    def _release_traces(self) -> None:
        for var, callback in self._traces:
            try:
                var.trace_remove("write", callback)
            except (tk.TclError, ValueError):
                pass
        self._traces.clear()

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        self.controller.detach_wizard(self)
        self._release_traces()

    # ==================================================================
    # 杂项
    # ==================================================================

    def _grab(self) -> None:
        """全局只允许一个 grab：已经有别的窗口拿着就绝不抢。"""
        try:
            current = self.grab_current()
        except tk.TclError:
            return
        if current is not None and current is not self:
            return
        try:
            self.grab_set()
            self.focus_set()
        except tk.TclError:
            pass

    def _place(self, parent) -> None:
        """按真实请求尺寸 + 父窗口/屏幕位置定死几何，再显示。

        ``winfo_rootx/width`` 在父窗口尚未完成布局时可能只拿到 1 —— 那种情况直接
        退回屏幕居中，保证窗口第一次出现就在最终位置，不会「出现后再跳」。
        """
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        try:
            want_w = max(self.winfo_reqwidth(), theme.px(880))
            want_h = max(self.winfo_reqheight(), theme.px(740))
        except tk.TclError:
            want_w, want_h = theme.px(880), theme.px(740)
        width = min(want_w, int(screen_w * 0.94))
        height = min(want_h, int(screen_h * 0.90))

        try:
            parent_w = parent.winfo_width()
            parent_h = parent.winfo_height()
            parent_x = parent.winfo_rootx()
            parent_y = parent.winfo_rooty()
        except tk.TclError:
            parent_w = parent_h = 0
            parent_x = parent_y = 0
        if parent_w > theme.px(120) and parent_h > theme.px(80):
            x = parent_x + max(0, (parent_w - width) // 2)
            y = parent_y + max(0, (parent_h - height) // 2)
        else:  # 父窗口还没布局好：屏幕居中，别赌 parent 的临时值
            x = max(0, (screen_w - width) // 2)
            y = max(0, (screen_h - height) // 3)
        x = max(0, min(x, screen_w - width))
        y = max(0, min(y, screen_h - height))
        self.geometry(f"{width}x{height}+{x}+{y}")
        try:
            self.deiconify()
        except tk.TclError:
            pass

    def _focus_later(self, widget) -> None:
        def focus() -> None:
            try:
                widget.focus_set()
            except tk.TclError:
                pass

        try:
            self.after(30, focus)
        except tk.TclError:
            pass

    # ==================================================================
    # --smoke / 取证驱动接口
    # ==================================================================

    @property
    def step(self) -> int:
        return self._step

    @property
    def result_shown(self) -> bool:
        return self._result_shown

    @property
    def pending_chooser(self):
        return self._chooser

    @property
    def check_view(self):
        """第 4 步的 IssuesView（没建出来时返回 None，供控制器选择渲染目标）。"""
        return self._s4_issues

    def smoke_state(self) -> dict:
        return {
            "step": self._step,
            "title": STEPS[self._step - 1][1] if not self._result_shown else "结果",
            "next_text": self._next_btn.cget("text") if not self._result_shown else "完成",
            "next_state": self._next_btn.state() if not self._result_shown else (),
            "prev_state": self._prev_btn.state() if not self._result_shown else (),
            "packing": self._packing,
            "result": self._result_shown,
        }

    def smoke_try_next(self) -> tuple[bool, str]:
        """--smoke 用：能前进就前进，返回 (是否前进, 不能前进的原因)。"""
        enabled, reason, _level = self._gate(self._step)
        if not enabled:
            return False, reason
        before = self._step
        self._on_next()
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        advanced = (
            self._step != before
            or self._packing
            or self._result_shown
            or self._pending_result is not None
        )
        return advanced, ""

    def smoke_select_appearance(self, folder: str) -> str:
        """驱动脚本用：等价于在第 1 步选了 folder（多个候选时弹选择框）。"""
        result = self._select_appearance(folder)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        return result

    def smoke_select_voice(self, folder: str) -> dict:
        scan = self._select_voice(folder)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        return scan

    def smoke_close_chooser(self) -> None:
        chooser = self._chooser
        if chooser is not None:
            chooser.close()
            self._chooser = None

    def smoke_select_library(self, folder: str) -> str:
        """驱动脚本用：等价于在第 4 步选了模型库目录并触发匹配。"""
        self._select_library(folder)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        return self.controller.match_selected

    def smoke_open_binding(self) -> str:
        """驱动脚本用：展开「可选：绑定 Live2D 模型」并返回一行状态。"""
        if self._s4_fold is not None:
            self._s4_fold.set_open(True)
        self._refresh_binding()
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        return self._binding_status()

    def smoke_open_result_details(self) -> None:
        """驱动脚本用：展开结果页的「详情」折叠区。"""
        if self._result_fold is not None:
            self._result_fold.set_open(True)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass

    def smoke_language_text(self) -> str:
        """--smoke-v3 语言用例：第 4 步当前显示的语言行（未显示返回空串）。"""
        try:
            if not self._s4_language.winfo_manager():
                return ""
            return str(self._s4_language.cget("text") or "")
        except (tk.TclError, AttributeError):
            return ""


class ModelChooser(tk.Toplevel):
    """「找到多个 model3.json」选择框：列出每个候选的相对路径 + 完整路径，绝不静默挑。"""

    def __init__(self, parent, candidates: list[dict], *, on_pick):
        super().__init__(parent)
        self._candidates = list(candidates)
        self._on_pick = on_pick
        self._closed = False
        self._prev_grab = None

        self.title("发现多个 Live2D 模型")
        self.configure(bg=theme.BG)
        self.transient(parent)
        self.resizable(False, False)

        card = widgets.RoundedCard(self, surface=theme.BG, pad=(20, 16))
        card.pack(fill="both", expand=True, padx=theme.px(14), pady=theme.px(14))
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        tk.Label(
            body, text="发现多个 .model3.json", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.H2, anchor="w",
        ).grid(row=0, column=0, sticky="w")
        tk.Label(
            body,
            text=(
                "同一个目录里找到多个模型（常见于 normal / destroy / exp 多套表情）。\n"
                "请选一个作为这张卡的外观入口 —— 不选的话不会自动挑。"
            ),
            bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w",
            justify="left", wraplength=theme.px(520),
        ).grid(row=1, column=0, sticky="ew", pady=(theme.px(4), theme.px(10)))

        self._listbox = tk.Listbox(
            body,
            height=min(8, max(3, len(self._candidates))),
            bg=theme.PANEL_2,
            fg=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            highlightthickness=0,
            bd=0,
            activestyle="none",
            font=theme.SMALL,
            exportselection=False,
        )
        for item in self._candidates:
            self._listbox.insert("end", str(item.get("label") or item.get("entry") or ""))
        self._listbox.grid(row=2, column=0, sticky="ew")
        self._listbox.bind("<<ListboxSelect>>", lambda _e: self._refresh_detail())
        self._listbox.bind("<Double-Button-1>", lambda _e: self._pick())

        self._detail = tk.Label(
            body, text="", bg=theme.PANEL_2, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(520),
        )
        self._detail.grid(row=3, column=0, sticky="ew", pady=(theme.px(8), 0))

        buttons = tk.Frame(body, bg=theme.PANEL)
        buttons.grid(row=4, column=0, sticky="ew", pady=(theme.px(14), 0))
        widgets.PrimaryButton(
            buttons, text="使用这个", command=self._pick, height=34, padx=18
        ).pack(side="left")
        widgets.GhostButton(
            buttons, text="取消", command=self.close, height=34, padx=18
        ).pack(side="right")

        if self._candidates:
            self._listbox.selection_set(0)
            self._refresh_detail()

        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<Return>", lambda _e: self._pick())
        self.update_idletasks()
        self._center(parent)
        self._take_grab()
        self.bind("<Map>", lambda _e: widgets.apply_dark_titlebar(self), add="+")

    def _take_grab(self) -> None:
        """接管全局 grab：先记下原持有者（通常是打包向导），关闭时再还回去。"""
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

    def _refresh_detail(self) -> None:
        index = self._selected_index()
        if index is None:
            self._detail.configure(text="")
            return
        item = self._candidates[index]
        self._detail.configure(
            text=f"完整路径：{item.get('path')}\n组装后会复制到临时目录的 live2d/{item.get('entry')}"
        )

    def _selected_index(self):
        selection = self._listbox.curselection()
        if not selection:
            return None
        index = int(selection[0])
        return index if 0 <= index < len(self._candidates) else None

    def _pick(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        candidate = self._candidates[index]
        callback = self._on_pick
        self.close()
        if callable(callback):
            callback(candidate)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # 先 release 自己（只在自己持有 grab 时），再 destroy；最后把 grab 还给
        # 原持有者（打包向导）。Tk 的 grab 是全局单例，不能只 release 不恢复。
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
            except tk.TclError:
                pass

    def _center(self, parent) -> None:
        width = self.winfo_reqwidth()
        height = self.winfo_reqheight()
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = y = 80
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")


__all__ = ["PackWizard", "ModelChooser", "STEPS", "RESULT_PAUSE_MS"]
