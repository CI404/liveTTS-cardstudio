"""「体检已有卡」页：选 .lcard → 文件信息 → 校验结果（与打包页共用 IssuesView）→ 解包。

这一页的重点是双轨判断：
「结构可解析 parsable」与「当前 App 可导入 importable」是两件事，
旧版 v1 无语音卡就落在"能读、不能导入"这一格。界面必须把它说清楚，
而不是笼统显示"文件损坏"或只显示第一条错误。
"""

from __future__ import annotations

import json
import os
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

try:  # 允许 gui.app 以脚本或包两种方式导入
    from . import theme
    from . import widgets
    from .guide import CHECK_GUIDE
    from .issues_view import IssuesView
    from .pack_tab import human_bytes
    from .tasks import BackgroundTask
except ImportError:  # pragma: no cover
    import theme  # type: ignore[no-redef]
    import widgets  # type: ignore[no-redef]
    from guide import CHECK_GUIDE  # type: ignore[no-redef]
    from issues_view import IssuesView  # type: ignore[no-redef]
    from pack_tab import human_bytes  # type: ignore[no-redef]
    from tasks import BackgroundTask  # type: ignore[no-redef]


class InspectTab(tk.Frame):
    def __init__(self, master, *, backend, app):
        super().__init__(master, bg=theme.BG)
        self.backend = backend
        self.app = app

        self._result: dict | None = None
        self._last_unpack_dir: str | None = None
        self._task = None
        self._seq = 0

        self.path_var = tk.StringVar()
        self.info_vars = {
            key: tk.StringVar(value="—")
            for key in (
                "bytes",
                "entries",
                "uncompressed",
                "format",
                "id",
                "name",
                "subtitle",
                "author",
                "avatar",
                "view",
                "voice",
                "top_level",
            )
        }

        self.grid_columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self._build_path_row()
        self._build_info()
        self._build_issues()
        self._build_bottom()

        self.issues.set_guide_text(CHECK_GUIDE)

    # ==================================================================
    # 构建
    # ==================================================================

    def _build_path_row(self) -> None:
        card = widgets.RoundedCard(self, pad=(16, 12))
        card.grid(row=0, column=0, sticky="ew", pady=(theme.px(10), theme.px(8)))
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        widgets.card_title(body, ".lcard 文件", "选一张卡，看它能不能被当前 App 导入").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, theme.px(8))
        )

        self.path_entry = widgets.DarkEntry(body, textvariable=self.path_var, font=theme.BODY)
        self.path_entry.grid(row=1, column=0, sticky="ew", padx=(0, theme.px(10)))
        self.path_entry.bind("<Return>", lambda _e: self._load_current_path())

        widgets.PrimaryButton(
            body, text="选择 .lcard…", command=self.choose_file, height=34, padx=16
        ).grid(row=1, column=1, padx=(0, theme.px(8)))
        widgets.GhostButton(
            body, text="重新体检", command=self._load_current_path, height=34
        ).grid(row=1, column=2, padx=(0, theme.px(8)))
        widgets.GhostButton(
            body, text="去「打包」页", command=self._go_pack, height=34
        ).grid(row=1, column=3)

    def _build_info(self) -> None:
        card = widgets.RoundedCard(self, pad=(16, 10))
        card.grid(row=1, column=0, sticky="ew", pady=(0, theme.px(8)))
        box = card.body
        for col in (1, 3, 5):
            box.grid_columnconfigure(col, weight=1)
        box.grid_columnconfigure(0, weight=0)

        widgets.card_title(box, "文件信息", "manifest.json 与压缩包结构").grid(
            row=0, column=0, columnspan=7, sticky="w", pady=(0, theme.px(6))
        )

        self._add_pair(box, 1, 0, "文件大小", "bytes")
        self._add_pair(box, 1, 2, "条目数", "entries")
        self._add_pair(box, 1, 4, "解压后", "uncompressed")

        self._add_pair(box, 2, 0, "格式 / 版本", "format")
        self._add_pair(box, 2, 2, "ID", "id")
        self._add_pair(box, 2, 4, "名字", "name")

        self._add_pair(box, 3, 0, "副标题", "subtitle")
        self._add_pair(box, 3, 2, "作者", "author")
        self._add_pair(box, 3, 4, "取景", "view")

        self._add_pair(box, 4, 0, "外观", "avatar", colspan=3)
        self._add_pair(box, 4, 4, "语音", "voice", colspan=1)

        self._add_pair(box, 5, 0, "顶层目录", "top_level", colspan=5)

        # manifest.json 预览放在右侧（和左边 5 行信息并排），
        # 这样信息卡的高度由行数决定，不用再为它单独占一大块纵向空间。
        manifest_box = tk.Frame(box, bg=theme.PANEL)
        manifest_box.grid(
            row=1, column=6, rowspan=5, sticky="nsew",
            padx=(theme.px(16), 0), pady=(theme.px(2), 0),
        )
        manifest_box.grid_rowconfigure(0, weight=1)
        manifest_box.grid_columnconfigure(0, weight=1)
        self.manifest_text = tk.Text(
            manifest_box,
            width=34,
            height=6,
            wrap="none",
            bd=0,
            highlightthickness=0,
            bg=theme.PANEL_2,
            fg=theme.TEXT_SUB,
            insertbackground=theme.TEXT,
            selectbackground=theme.ACCENT_DK,
            selectforeground=theme.ON_ACCENT,
            font=theme.MONO,
            padx=theme.px(10),
            pady=theme.px(6),
        )
        self.manifest_text.grid(row=0, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(manifest_box, orient="vertical", command=self.manifest_text.yview)
        yscroll.grid(row=0, column=1, sticky="ns", padx=(theme.px(6), 0))
        xscroll = ttk.Scrollbar(manifest_box, orient="horizontal", command=self.manifest_text.xview)
        xscroll.grid(row=1, column=0, sticky="ew", pady=(theme.px(6), 0))
        self.manifest_text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self._set_manifest_text("尚未体检：选择 .lcard 后这里会显示 manifest.json。")

    def _add_pair(self, parent, row: int, col: int, label: str, key: str, *, colspan: int = 1) -> None:
        tk.Label(
            parent, text=label, bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w"
        ).grid(row=row, column=col, sticky="nw", pady=(theme.px(2), 0))
        value = tk.Label(
            parent,
            textvariable=self.info_vars[key],
            bg=theme.PANEL,
            fg=theme.TEXT,
            font=theme.BODY,
            anchor="w",
            justify="left",
        )
        value.grid(
            row=row, column=col + 1, sticky="ew", padx=(theme.px(8), theme.px(16)),
            pady=(theme.px(2), 0), columnspan=colspan,
        )
        # 值可能很长（外观路径 / 顶层目录），按当前列宽折行而不是被裁掉：
        # 列宽由 grid 分配，这里在宽度变化时把 wraplength 跟上去。
        value.bind(
            "<Configure>",
            lambda event, lbl=value: lbl.configure(wraplength=max(theme.px(60), event.width - theme.px(2))),
            add="+",
        )

    def _build_issues(self) -> None:
        card = widgets.RoundedCard(self, pad=(14, 10))
        card.grid(row=2, column=0, sticky="nsew", pady=(0, theme.px(8)))
        card.body.grid_rowconfigure(0, weight=1)
        card.body.grid_columnconfigure(0, weight=1)
        self.issues = IssuesView(card.body, context="inspect")
        self.issues.grid(row=0, column=0, sticky="nsew")

    def _build_bottom(self) -> None:
        row = tk.Frame(self, bg=theme.BG)
        row.grid(row=3, column=0, sticky="ew", pady=(0, theme.px(12)))
        row.grid_columnconfigure(2, weight=1)

        self.unpack_btn = widgets.PrimaryButton(
            row, text="解包到…", command=self._unpack, height=34, padx=18
        )
        self.unpack_btn.grid(row=0, column=0, sticky="w")
        self.unpack_btn.state(["disabled"])

        self.open_dir_btn = widgets.GhostButton(
            row, text="打开解包目录", command=self._open_last_dir, height=34
        )
        self.open_dir_btn.grid(row=0, column=1, sticky="w", padx=(theme.px(8), 0))
        self.open_dir_btn.state(["disabled"])

        self.hint_var = tk.StringVar(
            value="解包后可回到「打包」页重新打包，补齐 vits/ 即可修复旧卡。"
        )
        self.hint_label = tk.Label(
            row,
            textvariable=self.hint_var,
            bg=theme.BG,
            fg=theme.TEXT_SUB,
            font=theme.SMALL,
            wraplength=theme.px(520),
            justify="right",
            anchor="e",
        )
        self.hint_label.grid(row=0, column=2, sticky="e", padx=(theme.px(12), 0))

    # ==================================================================
    # 交互
    # ==================================================================

    @property
    def is_busy(self) -> bool:
        return bool(self._task and self._task.running)

    def choose_file(self) -> None:
        initial = self.path_var.get().strip()
        if initial:
            initial_dir = str(Path(initial).parent)
        else:
            samples = Path(getattr(self.app, "samples_dir", "")) if getattr(self.app, "samples_dir", "") else Path.home()
            initial_dir = str(samples if samples.exists() else Path.home())
        path = filedialog.askopenfilename(
            title="选择 .lcard 角色卡",
            filetypes=[("角色卡", "*.lcard"), ("所有文件", "*.*")],
            initialdir=initial_dir,
        )
        if path:
            self.load_path(path)

    def _go_pack(self) -> None:
        switch = getattr(self.app, "switch_to_pack", None)
        if callable(switch):
            switch()

    def _load_current_path(self) -> None:
        path = self.path_var.get().strip()
        if not path:
            self.app.set_status("请先选择一个 .lcard 文件。")
            return
        self.load_path(path)

    def load_path(self, path: str) -> None:
        path = os.path.normpath(str(path))
        self.path_var.set(path)
        self.issues.set_busy(f"正在体检：{Path(path).name} …")
        self.app.set_status("正在体检 .lcard…")
        self._set_manifest_text("正在读取 manifest.json…")
        self.unpack_btn.state(["disabled"])

        self._seq += 1
        token = self._seq
        self._task = BackgroundTask(
            self,
            lambda progress, is_cancelled: self.backend.inspect(path),
            on_done=lambda result: self._on_inspect_done(token, result),
            on_error=lambda exc, tb: self._on_inspect_error(token, exc, tb),
            name="cardstudio-inspect",
        )
        self._task.start()

    def _on_inspect_done(self, token: int, result) -> None:
        if token != self._seq:
            return
        if not isinstance(result, dict):
            self.issues.set_guide_text("体检器返回了无法识别的结果。")
            self.app.set_status("体检失败：结果格式异常。")
            return

        self._result = result
        report = self._extract_report(result)
        self._render_info(result)
        self.issues.set_report(report)

        counts = self.issues.counts()
        flags = (
            f"parsable={report.get('parsable')} / ok={report.get('ok')} / "
            f"importable={report.get('importable')}"
        )
        self.app.set_status(
            f"体检完成：{counts['error']} 个错误，{counts['warning']} 个警告，"
            f"{counts['info']} 条提示（{flags}）。"
        )
        self.unpack_btn.state(["!disabled"])

    def _on_inspect_error(self, token: int, exc: BaseException, tb: str) -> None:
        if token != self._seq:
            return
        print(tb)
        self.issues.set_guide_text(
            "体检器内部错误（不是这张卡的问题，是程序异常）：\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            "控制台有完整堆栈，请反馈给开发者。"
        )
        self.app.set_status(f"体检失败：{exc}")
        self.unpack_btn.state(["disabled"])

    @staticmethod
    def _extract_report(result: dict) -> dict:
        nested = result.get("report")
        if isinstance(nested, dict):
            return nested
        keys = ("ok", "parsable", "importable", "issues", "normalized_manifest")
        if any(key in result for key in keys):
            return {key: result.get(key) for key in keys}
        return {}

    # ==================================================================
    # 信息渲染
    # ==================================================================

    def _render_info(self, result: dict) -> None:
        path = self.path_var.get().strip()
        size = result.get("bytes")
        if not isinstance(size, (int, float)) and path and os.path.exists(path):
            try:
                size = os.path.getsize(path)
            except OSError:
                size = None
        self.info_vars["bytes"].set(human_bytes(size) if size is not None else "—")
        entries = result.get("entries")
        self.info_vars["entries"].set(str(entries) if isinstance(entries, int) else "—")
        uncompressed = result.get("uncompressed_bytes")
        self.info_vars["uncompressed"].set(
            human_bytes(uncompressed) if isinstance(uncompressed, (int, float)) else "—"
        )

        manifest = result.get("manifest")
        if not isinstance(manifest, dict):
            manifest = None
            for key in ("format", "id", "name"):
                if key in result:
                    manifest = result
                    break
        if manifest:
            version = manifest.get("version")
            fmt = manifest.get("format") or "—"
            self.info_vars["format"].set(f"{fmt}" + (f" v{version}" if version else ""))
            self.info_vars["id"].set(str(manifest.get("id") or "—"))
            self.info_vars["name"].set(str(manifest.get("name") or "—"))
            self.info_vars["subtitle"].set(str(manifest.get("subtitle") or "—"))
            self.info_vars["author"].set(str(manifest.get("author") or "—"))
            contents = manifest.get("contents")
            if not isinstance(contents, dict):
                contents = {}
            avatar = contents.get("avatar") or contents.get("live2d") or {}
            if isinstance(avatar, dict) and avatar.get("entry"):
                atype = avatar.get("type") or ("live2d" if "live2d" in contents else "—")
                self.info_vars["avatar"].set(f"{atype} · {avatar['entry']}")
                self.info_vars["view"].set(str(avatar.get("viewHint") or avatar.get("view_hint") or "auto"))
            else:
                self.info_vars["avatar"].set("没有外观块")
                self.info_vars["view"].set("—")
            voice = contents.get("voice") or contents.get("vits") or {}
            if isinstance(voice, dict) and voice.get("dir"):
                rate = voice.get("sampleRate") or voice.get("sample_rate")
                self.info_vars["voice"].set(
                    f"{voice['dir']}" + (f"（{rate} Hz）" if rate else "")
                )
            else:
                self.info_vars["voice"].set("没有语音块")
            self._set_manifest_text(json.dumps(manifest, ensure_ascii=False, indent=2))
        else:
            for key in ("format", "id", "name", "subtitle", "author", "avatar", "view", "voice"):
                self.info_vars[key].set("—")
            self._set_manifest_text("（无法从包里读出 manifest.json）")

        top_level = result.get("top_level")
        if isinstance(top_level, (list, tuple)) and top_level:
            shown = [str(item) for item in top_level[:8]]
            text = "、".join(shown)
            if len(top_level) > 8:
                text += f" …（共 {len(top_level)} 个）"
            self.info_vars["top_level"].set(text)
        else:
            self.info_vars["top_level"].set("—")

    def _set_manifest_text(self, text: str) -> None:
        self.manifest_text.configure(state="normal")
        self.manifest_text.delete("1.0", "end")
        self.manifest_text.insert("1.0", text)
        self.manifest_text.configure(state="disabled")

    # ==================================================================
    # 解包
    # ==================================================================

    def _unpack(self) -> None:
        path = self.path_var.get().strip()
        if not path:
            return
        # 目标目录默认放在卡文件旁边，方便用户找到解包结果。
        initial = str(Path(path).parent)
        dest = filedialog.askdirectory(title="选择解包目标文件夹", initialdir=initial)
        if not dest:
            return
        dest = os.path.normpath(dest)
        self.unpack_btn.state(["disabled"])
        self.hint_var.set("正在解包…")
        self.app.set_status(f"正在解包到：{dest}")
        self._task = BackgroundTask(
            self,
            lambda progress, is_cancelled: self.backend.unpack(path, dest),
            on_done=self._on_unpack_done,
            on_error=self._on_unpack_error,
            name="cardstudio-unpack",
        )
        self._task.start()

    def _on_unpack_done(self, result) -> None:
        self.unpack_btn.state(["!disabled"])
        if not isinstance(result, dict) or result.get("ok") is False:
            message = "解包失败"
            if isinstance(result, dict) and result.get("error"):
                message = str(result["error"])
            self.app.set_status(message)
            self.hint_var.set(f"{message}（目标目录可能没有写权限，或文件被占用）")
            self.hint_label.configure(fg=theme.ERROR)
            return
        dest = result.get("out_path") or result.get("dest_dir") or ""
        self._last_unpack_dir = dest or None
        if dest:
            self.open_dir_btn.state(["!disabled"])
        entries = result.get("entries")
        self.app.set_status(
            f"已解包到：{dest}" + (f"（{entries} 个条目）" if entries else "")
        )
        # 不覆盖校验结果区（那里还有这张卡的体检报告），只在底部提示解包结果。
        self.hint_var.set(
            f"已解包 {entries or 0} 个条目到：{dest}。"
            "回到「打包」页选择该目录，补齐 vits/ 后重新打包即可修复旧卡。"
        )
        self.hint_label.configure(fg=theme.TEXT_SUB)

    def _on_unpack_error(self, exc: BaseException, tb: str) -> None:
        self.unpack_btn.state(["!disabled"])
        print(tb)
        self.app.set_status(f"解包失败：{exc}")
        self.hint_var.set(f"解包失败：{type(exc).__name__}: {exc}")
        self.hint_label.configure(fg=theme.ERROR)

    def _open_last_dir(self) -> None:
        if not self._last_unpack_dir:
            return
        try:
            subprocess.Popen(["explorer", os.path.normpath(self._last_unpack_dir)])
        except OSError as exc:
            self.app.set_status(f"打不开文件夹：{exc}")


__all__ = ["InspectTab"]
