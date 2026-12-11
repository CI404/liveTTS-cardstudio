"""「打包」页：选素材文件夹 → 自动校验 → 填卡片信息 → 打包（可取消）→ 复校产物。

线程模型（关键）：
* 校验、打包、复校全部交给 ``BackgroundTask``（子线程），主线程只做 Tk 操作；
* 每次任务带一个自增 token，回调先比 token，防止"连点重新校验"时旧结果覆盖新结果；
* 打包期间的取消只是 ``threading.Event``，由核心引擎轮询 ``cancel()``，界面绝不能
  直接 kill 线程（那样会留下半个 zip 和未关闭的文件句柄）。
"""

from __future__ import annotations

import os
import re
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

try:  # 允许 gui.app 以脚本或包两种方式导入
    from . import theme
    from . import widgets
    from .guide import MINIMAL_SUMMARY, MINIMAL_TREE
    from .issues_view import IssuesView
    from .tasks import BackgroundTask
except ImportError:  # pragma: no cover
    import theme  # type: ignore[no-redef]
    import widgets  # type: ignore[no-redef]
    from guide import MINIMAL_SUMMARY, MINIMAL_TREE  # type: ignore[no-redef]
    from issues_view import IssuesView  # type: ignore[no-redef]
    from tasks import BackgroundTask  # type: ignore[no-redef]


# 附录 A 常量：输入限制必须与核心引擎/App 完全一致，不能各写一套。
ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
RESERVED_IDS = ("builtin", "_import")
VIEW_HINTS = ("auto", "full", "bust")  # 界面顺序：默认 auto
_ID_ALLOWED = set("abcdefghijklmnopqrstuvwxyz0123456789_-")

PACK_GUIDE = (
    "尚未校验。选择素材文件夹后会自动运行「目录模式」校验。\n\n"
    + MINIMAL_TREE
    + "\n\n"
    + MINIMAL_SUMMARY
)


def human_bytes(size: float) -> str:
    """字节数转成人看得懂的单位（进度显示用）。"""
    try:
        value = float(size)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"




def _manifest_chips(manifest) -> list[dict]:
    """把归一化清单里识别到的内容块拆成一小组 chip（比一整行字好扫）。

    返回 [{'text': ..., 'fg': ...}]，颜色只取 theme 色板。
    """
    if not isinstance(manifest, dict) or not manifest:
        return []
    contents = manifest.get("contents")
    if not isinstance(contents, dict):
        contents = manifest

    chips: list[dict] = []
    avatar = contents.get("avatar") or contents.get("live2d") or {}
    if isinstance(avatar, dict) and avatar.get("entry"):
        chips.append({"text": f"外观 {avatar['entry']}", "fg": theme.INFO})
        hint = avatar.get("viewHint") or avatar.get("view_hint") or ""
        if hint:
            chips.append({"text": f"取景 {hint}", "fg": theme.ACCENT})
    voice = contents.get("voice") or contents.get("vits") or {}
    if isinstance(voice, dict) and voice.get("dir"):
        rate = voice.get("sampleRate") or voice.get("sample_rate")
        chips.append(
            {
                "text": f"语音 {voice['dir']}" + (f" · {rate} Hz" if rate else ""),
                "fg": theme.ACCENT,
            }
        )
    for key, label in (("persona", "人格"), ("lines", "台词")):
        value = contents.get(key)
        if isinstance(value, str) and value:
            chips.append({"text": f"{label} {value}"})
    version = manifest.get("version")
    if version:
        chips.append({"text": f"清单 v{version}", "fg": theme.TEXT_DIM})
    return chips


class PackTab(tk.Frame):
    def __init__(self, master, *, backend, app):
        super().__init__(master, bg=theme.BG)
        self.backend = backend          # 真实核心引擎或 mock_core
        self.app = app                  # 提供 set_status()/samples_dir/smoke/switch_to_pack()

        # ---- 状态 ------------------------------------------------------
        self._dir_report: dict | None = None
        self._artifact_report: dict | None = None
        self._validating = False
        self._packing = False
        self._cancel_requested = False
        self._pack_result: dict | None = None
        self._task = None               # 最近的 validate 任务
        self._pack_task = None
        self._post_task = None
        self._seq_validate = 0
        self._seq_pack = 0
        self._seq_post = 0
        self._done_dialog_open = False
        self._pack_attempted = False    # 本次素材是否已尝试过打包（保护进度区文案）
        self._id_auto = True
        self._out_auto = True
        self._suppress_id_trace = False
        self._suppress_out_trace = False
        self._inputs: list[tk.Misc] = []

        # ---- 变量 ------------------------------------------------------
        self.src_var = tk.StringVar()
        self.id_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.subtitle_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.view_var = tk.StringVar(value="auto")
        self.out_var = tk.StringVar()

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0, minsize=theme.px(360))
        self.rowconfigure(2, weight=1)  # 校验结果占满剩余高度

        self._build_folder_card()
        self._build_form_card()
        self._build_issues_card()
        self._build_output_card()

        self.id_var.trace_add("write", self._on_id_edited)
        self.out_var.trace_add("write", self._on_out_edited)

        self.issues.set_guide_text(PACK_GUIDE)
        self._refresh_id_state()
        self._refresh_pack_button()

    # ==================================================================
    # 构建
    # ==================================================================

    @staticmethod
    def _field_label(parent, text: str) -> tk.Label:
        return tk.Label(
            parent, text=text, bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL, anchor="w"
        )

    def _build_folder_card(self) -> None:
        card = widgets.RoundedCard(self, pad=(16, 10))
        card.grid(
            row=0, column=0, columnspan=2, sticky="ew",
            padx=theme.px(12), pady=(theme.px(10), theme.px(10)),
        )
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        widgets.card_title(body, "素材文件夹", "卡根目录，不需要 manifest.json").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, theme.px(4))
        )

        self.src_entry = widgets.DarkEntry(body, textvariable=self.src_var, font=theme.BODY)
        self.src_entry.grid(row=1, column=0, sticky="ew", padx=(0, theme.px(10)))
        self.src_entry.bind("<Return>", lambda _e: self._start_validate())
        self._inputs.append(self.src_entry)

        self.browse_btn = widgets.PrimaryButton(
            body, text="选择文件夹…", command=self.choose_folder, height=34, padx=16
        )
        self.browse_btn.grid(row=1, column=1, padx=(0, theme.px(8)))
        self._inputs.append(self.browse_btn)

        self.revalidate_btn = widgets.GhostButton(
            body, text="重新校验", command=self._start_validate, height=30
        )
        self.revalidate_btn.grid(row=1, column=2, padx=(0, theme.px(8)))
        self._inputs.append(self.revalidate_btn)

        self.guide_btn = widgets.GhostButton(
            body, text="素材清单", command=self._show_guide, height=30
        )
        self.guide_btn.grid(row=1, column=3)
        self._inputs.append(self.guide_btn)

    def _build_form_card(self) -> None:
        card = widgets.RoundedCard(self, pad=(16, 10))
        card.grid(
            row=1, column=0, columnspan=2, sticky="ew",
            padx=theme.px(12), pady=(0, theme.px(10)),
        )
        body = card.body
        body.grid_columnconfigure(1, weight=1, uniform="form")
        body.grid_columnconfigure(3, weight=1, uniform="form")

        widgets.card_title(body, "卡片信息", "写进 manifest.json").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, theme.px(4))
        )

        self._field_label(body, "ID").grid(row=1, column=0, sticky="w")
        self.id_entry = widgets.DarkEntry(body, textvariable=self.id_var, font=theme.BODY)
        self.id_entry.grid(row=1, column=1, sticky="ew", padx=(theme.px(10), theme.px(16)))
        self._inputs.append(self.id_entry)

        self.id_error = tk.Label(
            body,
            text="",
            bg=theme.PANEL,
            fg=theme.TEXT_SUB,
            font=theme.SMALL,
            anchor="w",
            justify="left",
            wraplength=theme.px(420),
        )
        self.id_error.grid(
            row=2, column=1, sticky="w", padx=(theme.px(10), theme.px(16)), pady=(theme.px(3), 0)
        )

        self._field_label(body, "名字").grid(row=1, column=2, sticky="w")
        self.name_entry = widgets.DarkEntry(body, textvariable=self.name_var, font=theme.BODY)
        self.name_entry.grid(row=1, column=3, sticky="ew")
        self._inputs.append(self.name_entry)

        self._field_label(body, "副标题").grid(row=3, column=0, sticky="w", pady=(theme.px(6), 0))
        self.subtitle_entry = widgets.DarkEntry(
            body, textvariable=self.subtitle_var, font=theme.BODY
        )
        self.subtitle_entry.grid(
            row=3, column=1, sticky="ew", padx=(theme.px(10), theme.px(16)), pady=(theme.px(6), 0)
        )
        self._inputs.append(self.subtitle_entry)

        self._field_label(body, "作者").grid(row=3, column=2, sticky="w", pady=(theme.px(6), 0))
        self.author_entry = widgets.DarkEntry(body, textvariable=self.author_var, font=theme.BODY)
        self.author_entry.grid(row=3, column=3, sticky="ew", pady=(theme.px(6), 0))
        self._inputs.append(self.author_entry)

        self._field_label(body, "取景").grid(row=4, column=0, sticky="w", pady=(theme.px(8), 0))
        view_box = tk.Frame(body, bg=theme.PANEL)
        view_box.grid(
            row=4, column=1, columnspan=3, sticky="w", padx=(theme.px(10), 0), pady=(theme.px(8), 0)
        )
        self.view_seg = widgets.Segmented(
            view_box,
            self.view_var,
            (
                ("auto", "auto 自动"),
                ("full", "full 全身"),
                ("bust", "bust 半身"),
            ),
            surface=theme.PANEL,
        )
        self.view_seg.pack(side="left")
        self._inputs.append(self.view_seg)
        tk.Label(
            view_box,
            text="外观类型固定为 live2d（扫描 live2d/*.model3.json）",
            bg=theme.PANEL,
            fg=theme.TEXT_DIM,
            font=theme.SMALL,
        ).pack(side="left", padx=(theme.px(10), 0), pady=(theme.px(4), 0))

        # 已识别：一组小 chip，比一整行「已识别：… ｜ … ｜ …」好扫
        self._field_label(body, "已识别").grid(row=5, column=0, sticky="w", pady=(theme.px(8), 0))
        self.detected_flow = widgets.ChipFlow(body, surface=theme.PANEL)
        self.detected_flow.grid(
            row=5, column=1, columnspan=3, sticky="ew", padx=(theme.px(10), 0), pady=(theme.px(8), 0)
        )
        self.detected_empty = tk.Label(
            body,
            text="尚未识别到内容块（外观 / 语音 / 人格 / 台词）",
            bg=theme.PANEL,
            fg=theme.TEXT_DIM,
            font=theme.SMALL,
            anchor="w",
        )
        self.detected_empty.grid(
            row=5, column=1, columnspan=3, sticky="w",
            padx=(theme.px(10), 0), pady=(theme.px(8), 0),
        )
        self._render_detected(None)

    def _build_issues_card(self) -> None:
        card = widgets.RoundedCard(self, pad=(14, 10))
        card.grid(
            row=2, column=0, sticky="nsew",
            padx=(theme.px(12), theme.px(6)), pady=(0, theme.px(12)),
        )
        card.body.grid_rowconfigure(0, weight=1)
        card.body.grid_columnconfigure(0, weight=1)
        self.issues = IssuesView(card.body, context="pack")
        self.issues.grid(row=0, column=0, sticky="nsew")

    def _build_output_card(self) -> None:
        card = widgets.RoundedCard(self, pad=(16, 12))
        card.grid(
            row=2, column=1, sticky="sew",
            padx=(theme.px(6), theme.px(12)), pady=(0, theme.px(12)),
        )
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        # 输出路径：标签单独一行，路径输入框才能拿到接近整卡的宽度
        self._field_label(body, "输出路径").grid(row=0, column=0, sticky="w", pady=(0, theme.px(4)))
        path_row = tk.Frame(body, bg=theme.PANEL)
        path_row.grid(row=1, column=0, sticky="ew")
        path_row.grid_columnconfigure(0, weight=1)
        self.out_entry = widgets.DarkEntry(path_row, textvariable=self.out_var, font=theme.BODY)
        self.out_entry.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(10)))
        self._inputs.append(self.out_entry)
        save_btn = widgets.GhostButton(path_row, text="另存为…", command=self.choose_output, height=30)
        save_btn.grid(row=0, column=1)
        self._inputs.append(save_btn)

        action_row = tk.Frame(body, bg=theme.PANEL)
        action_row.grid(row=2, column=0, sticky="ew", pady=(theme.px(12), 0))
        action_row.grid_columnconfigure(1, weight=1)

        self.pack_btn = widgets.PrimaryButton(action_row, text="开始打包", command=self.start_pack)
        self.pack_btn.grid(row=0, column=0, sticky="w")

        self.progress = widgets.SlimProgress(action_row, surface=theme.PANEL, height=10)
        self.progress.grid(row=0, column=1, sticky="ew", padx=(theme.px(12), theme.px(8)))

        self.progress_pct = tk.Label(
            action_row, text="0%", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            width=5, anchor="e",
        )
        self.progress_pct.grid(row=0, column=2, padx=(0, theme.px(8)))

        self.cancel_btn = widgets.GhostButton(
            action_row, text="取消", command=self._cancel_pack, height=30, padx=16
        )
        self.cancel_btn.grid(row=0, column=3)
        self.cancel_btn.state(["disabled"])

        self.progress_info = tk.Label(
            body,
            text="尚未开始：先选择素材文件夹",
            bg=theme.PANEL,
            fg=theme.TEXT_SUB,
            font=theme.SMALL,
            anchor="w",
            justify="left",
            wraplength=theme.px(300),
        )
        self.progress_info.grid(row=3, column=0, sticky="ew", pady=(theme.px(6), 0))

    def _render_detected(self, manifest) -> None:
        chips = _manifest_chips(manifest)
        if chips:
            self.detected_flow.set_chips(chips)
            self.detected_flow.grid()
            self.detected_empty.grid_remove()
        else:
            self.detected_flow.grid_remove()
            self.detected_empty.grid()

    # ==================================================================
    # 对外接口
    # ==================================================================

    @property
    def is_busy(self) -> bool:
        return bool(
            self._packing
            or self._validating
            or (self._pack_task and self._pack_task.running)
            or (self._post_task and self._post_task.running)
        )

    def choose_folder(self) -> None:
        initial = self.src_var.get().strip() or str(Path.home())
        path = filedialog.askdirectory(
            title="选择素材文件夹（卡根目录，不需要 manifest.json）",
            initialdir=initial,
            mustexist=True,
        )
        if path:
            self.load_folder(path)

    def load_folder(self, path: str) -> None:
        path = os.path.normpath(str(path))
        self.src_var.set(path)
        self._maybe_autofill(path)
        if self._out_auto or not self.out_var.get().strip():
            self._set_default_output(path)
        self._start_validate()

    def start_pack(self) -> None:
        if self.is_busy:
            return
        reasons = self._blocking_reasons()
        if reasons:
            self.app.set_status("暂不能打包：" + "、".join(reasons))
            return

        src = self.src_var.get().strip()
        out = self.out_var.get().strip()
        if not out.lower().endswith(".lcard"):
            out += ".lcard"
            self._set_output(out, auto=True)

        if os.path.exists(out) and not getattr(self.app, "smoke", False):
            if not messagebox.askyesno(
                "覆盖确认", f"输出文件已存在：\n{out}\n\n要覆盖它吗？", parent=self.winfo_toplevel()
            ):
                return

        # meta 的键名没有硬性规定，按核心引擎 pack 的 docstring 约定传
        # （id/name/subtitle/author/view_hint）；core 与 mock 都认这套键。
        meta = {
            "id": self.id_var.get().strip(),
            "name": self.name_var.get().strip(),
            "subtitle": self.subtitle_var.get().strip(),
            "author": self.author_var.get().strip(),
            "view_hint": self.view_var.get() or "auto",
        }

        self._cancel_requested = False
        self._pack_result = None
        self._pack_attempted = True
        self._packing = True
        self._set_form_enabled(False)
        self.cancel_btn.state(["!disabled"])
        self.progress.set_progress(0, 100)
        self.progress_pct.configure(text="0%")
        self.progress_info.configure(text="正在准备打包…")
        self.app.set_status("正在打包…")
        self._refresh_pack_button()

        self._seq_pack += 1
        token = self._seq_pack

        def work(progress, is_cancelled):
            return self.backend.pack(
                src, out, meta=meta, progress=progress, cancel=is_cancelled
            )

        self._pack_task = BackgroundTask(
            self,
            work,
            on_progress=self._on_pack_progress,
            on_done=lambda result: self._on_pack_done(token, result),
            on_error=lambda exc, tb: self._on_pack_error(token, exc, tb),
            name="cardstudio-pack",
        )
        self._pack_task.start()

    def _show_guide(self) -> None:
        show = getattr(self.app, "show_guide_dialog", None)
        if callable(show):
            show()

    def apply_smoke_data(
        self,
        *,
        folder: str | None = None,
        out_path: str | None = None,
        card_id: str = "minimal",
        name: str = "最小测试卡",
        subtitle: str = "CardStudio 夹具",
        author: str = "CardStudio",
        view: str = "bust",
    ) -> None:
        """--smoke 用：填入一套确定的演示数据（不影响正常使用路径）。"""
        if folder:
            self.load_folder(folder)
        if out_path:
            self._set_output(str(out_path), auto=False)
        self._set_id(card_id, auto=False)
        self.name_var.set(name)
        self.subtitle_var.set(subtitle)
        self.author_var.set(author)
        self.view_var.set(view)
        self._refresh_pack_button()

    # ==================================================================
    # ID / 输出路径
    # ==================================================================

    @staticmethod
    def _slugify(name: str) -> str:
        """文件夹名转 ID：小写、非法字符换下划线、截到 32。

        只用于"用户还没填 ID"时的默认值（需求要求自动填充）。用户自己输入的
        ID 绝不静默清洗 —— 规则明确要求非法 ID 报错让用户改。
        """
        slug = re.sub(r"[^a-z0-9_-]+", "_", (name or "").strip().lower())
        slug = slug.strip("_")
        return (slug[:32] or "card")

    def _maybe_autofill(self, path: str) -> None:
        if self.id_var.get().strip() and not self._id_auto:
            return
        folder = Path(path).name
        if folder:
            self._set_id(self._slugify(folder), auto=True)

    def _set_id(self, value: str, *, auto: bool) -> None:
        self._suppress_id_trace = True
        try:
            self.id_var.set(value)
        finally:
            self._suppress_id_trace = False
        self._id_auto = auto
        self._refresh_id_state()
        self._refresh_pack_button()

    def _set_output(self, value: str, *, auto: bool) -> None:
        self._suppress_out_trace = True
        try:
            self.out_var.set(value)
        finally:
            self._suppress_out_trace = False
        self._out_auto = auto
        self._refresh_pack_button()

    def _set_default_output(self, path: str) -> None:
        src = Path(path)
        self._set_output(str(src.parent / f"{src.name}.lcard"), auto=True)

    def choose_output(self) -> None:
        current = self.out_var.get().strip()
        initial_dir = str(Path(current).parent) if current else (
            str(Path(self.src_var.get().strip()).parent) if self.src_var.get().strip() else str(Path.home())
        )
        initial_file = Path(current).name if current else "card.lcard"
        path = filedialog.asksaveasfilename(
            title="另存为 .lcard",
            defaultextension=".lcard",
            filetypes=[("角色卡", "*.lcard"), ("所有文件", "*.*")],
            initialdir=initial_dir,
            initialfile=initial_file,
        )
        if path:
            self._set_output(os.path.normpath(path), auto=False)

    def _on_out_edited(self, *_args) -> None:
        if self._suppress_out_trace:
            return
        self._out_auto = False
        self._refresh_pack_button()

    def _on_id_edited(self, *_args) -> None:
        if self._suppress_id_trace:
            return
        self._id_auto = False
        self._refresh_id_state()
        self._refresh_pack_button()

    def _id_problem(self) -> str:
        """返回 ID 的问题描述；合法时返回空串。文案要能告诉用户"具体哪里不对"。"""
        value = self.id_var.get()
        if not value:
            return "请填写 ID：只允许小写字母、数字、下划线、短横线，1–32 个字符"
        problems: list[str] = []
        illegal = [ch for ch in value if ch not in _ID_ALLOWED]
        upper = sorted({ch for ch in illegal if ch.isupper()})
        others = sorted({ch for ch in illegal if not ch.isupper()})
        if upper:
            problems.append(f"含大写字母「{''.join(upper)}」，ID 只能用小写")
        if others:
            shown = "、".join(
                f"「{ch}」" if not ch.isspace() else "空格" for ch in others[:5]
            )
            problems.append(f"含非法字符 {shown}（只允许小写字母、数字、下划线、短横线）")
        if not problems and len(value) > 32:
            problems.append(f"超过 32 个字符（当前 {len(value)}）")
        if not problems and value in RESERVED_IDS:
            problems.append(f"「{value}」是 App 保留名，请换一个")
        if not problems and not ID_RE.match(value):
            problems.append("不符合 ^[a-z0-9_-]{1,32}$ 规则")
        return "；".join(problems)

    def _refresh_id_state(self) -> None:
        problem = self._id_problem()
        self.id_entry.set_invalid(bool(problem))
        if problem:
            self.id_error.configure(text=f"✖ {problem}", fg=theme.ERROR)
        else:
            self.id_error.configure(
                text="ID 合法（会作为安装目录名，只能是小写 ASCII）",
                fg=theme.TEXT_SUB,
            )

    # ==================================================================
    # 校验
    # ==================================================================

    def _start_validate(self) -> None:
        if self._packing:
            return
        src = self.src_var.get().strip()
        if not src:
            self._dir_report = None
            self.issues.set_guide_text(PACK_GUIDE)
            self._render_detected(None)
            self._refresh_pack_button()
            self.app.set_status("请先选择素材文件夹。")
            return

        self._validating = True
        self._dir_report = None
        # 重新校验 = 重新开始一轮；进度区文案回到"尚未开始"是合理的。
        self._pack_attempted = False
        self._pack_result = None
        self.issues.set_busy(f"正在校验素材：{Path(src).name} …")
        self.app.set_status("正在校验素材…")
        self._refresh_pack_button()

        self._seq_validate += 1
        token = self._seq_validate
        self._task = BackgroundTask(
            self,
            lambda progress, is_cancelled: self.backend.validate(src, mode="dir"),
            on_done=lambda report: self._on_validate_done(token, report),
            on_error=lambda exc, tb: self._on_validate_error(token, exc, tb),
            name="cardstudio-validate",
        )
        self._task.start()

    def _on_validate_done(self, token: int, report) -> None:
        if token != self._seq_validate:
            return  # 已经有更新的校验请求，丢弃这次结果
        self._validating = False
        self._dir_report = report if isinstance(report, dict) else {}
        self.issues.set_report(self._dir_report)
        self._render_detected(self._dir_report.get("normalized_manifest"))
        counts = self.issues.counts()
        self.app.set_status(
            f"目录校验完成：{counts['error']} 个错误，{counts['warning']} 个警告，"
            f"{counts['info']} 条提示。"
        )
        self._refresh_pack_button()

    def _on_validate_error(self, token: int, exc: BaseException, tb: str) -> None:
        if token != self._seq_validate:
            return
        self._validating = False
        self._dir_report = None
        self.issues.set_guide_text(
            "校验器内部错误（不是素材的问题，是程序异常）：\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            "请把这段信息反馈给开发者；控制台有完整堆栈。"
        )
        self._render_detected(None)
        self.app.set_status(f"校验失败：{exc}")
        print(tb)
        self._refresh_pack_button()

    # ==================================================================
    # 打包
    # ==================================================================

    def _blocking_reasons(self) -> list[str]:
        if self._packing:
            return ["正在打包…"]
        if self._validating:
            return ["正在校验…"]
        if not self.src_var.get().strip():
            return ["请先选择素材文件夹"]
        if self._dir_report is None:
            return ["等待校验结果"]
        counts = self.issues.counts()
        if counts.get("error", 0):
            return [f"有 {counts['error']} 个错误未解决"]
        if self._dir_report.get("ok") is False:
            return ["校验未通过"]
        if self._dir_report.get("importable") is False:
            return ["产物不会被导入"]
        if self._id_problem():
            return ["ID 不合法"]
        if not self.out_var.get().strip():
            return ["请填写输出路径"]
        return []

    def _refresh_pack_button(self) -> None:
        reasons = self._blocking_reasons()
        # 按钮文案固定为「开始打包」：原来把整串阻塞原因塞进按钮文字，
        # 既把按钮拉得超宽（挤掉旁边的校验结果卡），在深色主题下也很难读。
        # 原因改由下面那行进度说明承载，信息量不变。
        self.pack_btn.configure(text="开始打包")
        if reasons:
            self.pack_btn.state(["disabled"])
        else:
            self.pack_btn.state(["!disabled"])
        self._refresh_progress_hint(reasons)

    def _refresh_progress_hint(self, reasons: list[str]) -> None:
        """进度说明行：忙态说「正在校验…」，空等用户操作才加「尚未开始：」。

        原来的写法不问状态一律拼前缀，校验进行中会显示成
        「尚未开始：正在校验…」——一句话自相矛盾。
        """
        if self._packing:
            return  # 打包中这一行由进度回调写，不能被覆盖
        if self._validating:
            self.progress_info.configure(text="正在校验…")
            return
        if self._pack_attempted:
            return  # 已经打过包：保留完成 / 失败 / 取消的真实结果
        if not reasons:
            self.progress_info.configure(text="尚未开始：校验通过，可以打包")
            return
        reason = reasons[0]
        if reason.startswith("正在"):
            self.progress_info.configure(text=reason)
        else:
            self.progress_info.configure(text=f"尚未开始：{reason}")

    def _set_form_enabled(self, enabled: bool) -> None:
        for widget in self._inputs:
            widgets.set_enabled(widget, enabled)

    def _on_pack_progress(self, done, total, current) -> None:
        if not self._packing:
            return
        try:
            done_i = int(done)
            total_i = int(total)
        except (TypeError, ValueError):
            return
        total_i = max(total_i, 1)
        pct = min(100.0, max(0.0, done_i * 100.0 / total_i))
        self.progress.set_progress(min(done_i, total_i), total_i)
        self.progress_pct.configure(text=f"{pct:.0f}%")
        self.progress_info.configure(
            text=f"已完成 {human_bytes(done_i)} / {human_bytes(total_i)} · 当前：{current}"
        )

    def _on_pack_done(self, token: int, result) -> None:
        if token != self._seq_pack:
            return
        self._packing = False
        self.cancel_btn.state(["disabled"])

        cancelled = self._cancel_requested or (
            isinstance(result, dict) and result.get("cancelled")
        )
        if cancelled:
            self._cancel_requested = False
            self._apply_cancelled_state()
            return

        if not isinstance(result, dict):
            self._pack_failed("打包器返回了无法识别的结果。")
            return

        self._pack_result = result
        if result.get("ok") is False:
            self._pack_failed(result.get("error") or "打包失败（核心引擎未给出原因）。", result.get("report"))
            return

        out_path = result.get("out_path") or self.out_var.get()
        self.progress_pct.configure(text="100%")
        self.progress_info.configure(
            text=f"打包完成：{human_bytes(result.get('bytes') or 0)} · "
            f"{result.get('entries') or 0} 个条目 · 正在重新校验产物…"
        )
        self.app.set_status(f"打包完成，正在对产物跑一次 .lcard 完整校验：{out_path}")

        # 需求：打包完成后必须对产物再跑一次 lcard 模式完整校验，结果给用户看。
        self._seq_post += 1
        ptoken = self._seq_post
        self._post_task = BackgroundTask(
            self,
            lambda progress, is_cancelled: self.backend.validate(out_path, mode="lcard"),
            on_done=lambda report: self._on_post_validate_done(ptoken, report, out_path),
            on_error=lambda exc, tb: self._on_post_validate_error(ptoken, exc, tb, out_path),
            name="cardstudio-postvalidate",
        )
        self._post_task.start()

    def _on_pack_error(self, token: int, exc: BaseException, tb: str) -> None:
        if token != self._seq_pack:
            return
        self._packing = False
        self.cancel_btn.state(["disabled"])
        print(tb)
        if self._cancel_requested:
            self._cancel_requested = False
            self._apply_cancelled_state()
            return
        self._pack_failed(f"打包器内部错误：{type(exc).__name__}: {exc}")

    def _apply_cancelled_state(self) -> None:
        """取消是正常路径：不报错，但如实说明有没有留下半成品文件。"""
        self._set_form_enabled(True)
        self.cancel_btn.state(["disabled"])
        self._packing = False
        self.progress.set_progress(0, 100)
        self.progress_pct.configure(text="—")
        out = self.out_var.get().strip()
        leftover = bool(out) and Path(out).exists()
        if leftover:
            self.progress_info.configure(
                text=f"已取消打包：可能留下不完整文件，建议删除 {out}"
            )
        else:
            self.progress_info.configure(text="已取消打包（未生成产物文件）")
        self.app.set_status("打包已取消。")
        self._refresh_pack_button()

    def _on_post_validate_done(self, token: int, report, out_path: str) -> None:
        if token != self._seq_post:
            return
        self._set_form_enabled(True)
        if not isinstance(report, dict):
            report = {}
        self._artifact_report = report
        self.issues.set_report(report)
        self._render_detected(report.get("normalized_manifest"))
        counts = self.issues.counts()
        result = self._pack_result or {}
        self.progress_info.configure(
            text=f"打包完成：{human_bytes(result.get('bytes') or 0)} · "
            f"{result.get('entries') or 0} 个条目 · {out_path}"
        )
        self.app.set_status(
            f"打包完成：复校 {counts['error']} 个错误 / {counts['warning']} 个警告 / "
            f"{counts['info']} 条提示 —— {out_path}"
        )
        self._refresh_pack_button()
        self._show_done_dialog(report, out_path)

    def _on_post_validate_error(self, token: int, exc: BaseException, tb: str, out_path: str) -> None:
        if token != self._seq_post:
            return
        self._set_form_enabled(True)
        print(tb)
        self.progress_info.configure(text=f"打包完成，但产物复校失败：{out_path}")
        self.app.set_status(f"打包完成，但产物复校失败：{exc}")
        self._show_done_dialog(None, out_path, validate_error=str(exc))

    def _pack_failed(self, message: str, report=None) -> None:
        self._set_form_enabled(True)
        self.cancel_btn.state(["disabled"])
        self.progress.set_progress(0, 100)
        self.progress_pct.configure(text="—")
        self.progress_info.configure(text=f"打包失败：{message}")
        self.app.set_status(f"打包失败：{message}")
        if isinstance(report, dict):
            self.issues.set_report(report)
        else:
            self.issues.set_guide_text(
                "打包失败。\n\n"
                f"{message}\n\n"
                "常见原因：素材目录被占用、输出文件没有写权限、磁盘空间不足。"
            )
        self._refresh_pack_button()

    def _cancel_pack(self) -> None:
        if not self._packing or self._cancel_requested:
            return
        self._cancel_requested = True
        self.cancel_btn.state(["disabled"])
        self.progress_info.configure(text="正在取消…（等核心引擎处理完当前文件）")
        self.app.set_status("正在取消打包…")
        if self._pack_task is not None:
            self._pack_task.cancel()

    # ==================================================================
    # 完成对话框
    # ==================================================================

    def _show_done_dialog(self, report, out_path: str, validate_error: str = "") -> None:
        """三种措辞：成功 / 带警告 / 失败。按钮提供「打开所在文件夹」。"""
        issues = []
        if isinstance(report, dict):
            issues = [item for item in (report.get("issues") or []) if isinstance(item, dict)]
        errors = [i for i in issues if str(i.get("level")) == "error"]
        warnings = [i for i in issues if str(i.get("level")) == "warning"]

        if validate_error:
            variant = "error"
            headline = "产物已生成，但自动复校时出错（不是素材问题）。"
        elif errors:
            variant = "error"
            headline = (
                f"产物已生成，但校验发现 {len(errors)} 个错误 —— 当前 App 会拒绝导入，"
                "请按错误修复后重新打包。"
            )
        elif warnings:
            variant = "warning"
            headline = (
                f"打包成功，可以导入。另有 {len(warnings)} 条警告（不影响导入，"
                "建议看一遍）。"
            )
        else:
            variant = "success"
            headline = "打包成功，产物校验通过，可以直接导入 App。"

        lines = [f"输出文件：{out_path}"]
        try:
            size = os.path.getsize(out_path)
            lines.append(f"文件大小：{human_bytes(size)}")
        except OSError:
            pass
        if self._pack_result:
            entries = self._pack_result.get("entries")
            if entries:
                lines.append(f"条目数：{entries}")

        detail = issues[:3]
        for item in detail:
            mark = theme.LEVEL_MARK.get(str(item.get("level")), "ⓘ")
            code = item.get("code") or "?"
            message = str(item.get("message") or "")
            if len(message) > 90:
                message = message[:90] + "…"
            lines.append(f"{mark} {code}  {message}")
        if len(issues) > len(detail):
            lines.append(f"…还有 {len(issues) - len(detail)} 条，详见「校验结果」列表。")

        dialog = _DoneDialog(
            self.winfo_toplevel(),
            variant=variant,
            headline=headline,
            detail_lines=lines,
            out_path=out_path,
            auto_close_ms=1200 if getattr(self.app, "smoke", False) else 0,
        )
        self._done_dialog_open = True
        try:
            self.winfo_toplevel().wait_window(dialog)
        finally:
            self._done_dialog_open = False


class _DoneDialog(tk.Toplevel):
    """打包完成对话框（模态）：完成措辞 + 打开所在文件夹。"""

    TITLES = {
        "success": "打包完成",
        "warning": "打包完成（有警告）",
        "error": "打包完成，但校验未通过",
    }
    ICONS = {
        "success": ("✔", theme.OK),
        "warning": ("▲", theme.WARN),
        "error": ("✖", theme.ERROR),
    }

    def __init__(self, parent, *, variant, headline, detail_lines, out_path, auto_close_ms=0):
        super().__init__(parent)
        self.title(self.TITLES.get(variant, "打包完成"))
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.bind("<Escape>", lambda _e: self.destroy())

        card = widgets.RoundedCard(self, surface=theme.BG, pad=(18, 16))
        card.pack(fill="both", expand=True, padx=theme.px(14), pady=theme.px(14))
        body_frame = card.body
        body_frame.grid_columnconfigure(0, weight=1)

        mark, color = self.ICONS.get(variant, ("ⓘ", theme.TEXT_SUB))
        head = tk.Frame(body_frame, bg=theme.PANEL)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(
            head, text=mark, fg=color, bg=theme.PANEL, font=theme.H1
        ).pack(side="left", anchor="n")
        tk.Label(
            head,
            text=headline,
            bg=theme.PANEL,
            fg=theme.TEXT,
            font=theme.BODY,
            wraplength=theme.px(420),
            justify="left",
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(theme.px(10), 0))

        detail = tk.Text(
            body_frame,
            width=58,
            height=max(4, min(10, len(detail_lines) + 1)),
            wrap="word",
            bd=0,
            highlightthickness=0,
            bg=theme.PANEL_2,
            fg=theme.TEXT_SUB,
            insertbackground=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            font=theme.SMALL,
            padx=theme.px(10),
            pady=theme.px(8),
        )
        detail.insert("1.0", "\n".join(detail_lines))
        detail.configure(state="disabled")
        detail.grid(row=1, column=0, sticky="nsew", pady=(theme.px(12), 0))

        buttons = tk.Frame(body_frame, bg=theme.PANEL)
        buttons.grid(row=2, column=0, sticky="ew", pady=(theme.px(14), 0))
        widgets.PrimaryButton(
            buttons, text="打开所在文件夹", command=lambda: self._open_folder(out_path),
            height=34, padx=16,
        ).pack(side="left")
        widgets.GhostButton(
            buttons, text="复制路径", command=lambda: self._copy(out_path), height=34
        ).pack(side="left", padx=(theme.px(8), 0))
        widgets.GhostButton(buttons, text="关闭", command=self.destroy, height=34).pack(side="right")

        self.update_idletasks()
        self._center(parent)
        self.bind("<Map>", lambda _e: widgets.apply_dark_titlebar(self), add="+")
        if auto_close_ms:
            self.after(auto_close_ms, self.destroy)

    def _center(self, parent) -> None:
        width = max(self.winfo_reqwidth(), theme.px(480))
        height = self.winfo_reqheight()
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
        except tk.TclError:
            x = y = 100
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    @staticmethod
    def _open_folder(out_path: str) -> None:
        try:
            if os.path.exists(out_path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(out_path)])
            else:
                folder = os.path.dirname(out_path) or "."
                subprocess.Popen(["explorer", os.path.normpath(folder)])
        except OSError:
            pass

    @staticmethod
    def _copy(out_path: str) -> None:
        try:
            root = tk._default_root
            if root is not None:
                root.clipboard_clear()
                root.clipboard_append(out_path)
        except tk.TclError:
            pass


__all__ = ["PackTab", "human_bytes", "ID_RE", "RESERVED_IDS", "VIEW_HINTS"]
