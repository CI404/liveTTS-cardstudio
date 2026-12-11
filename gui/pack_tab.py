"""「打包」页 = 向导入口 + 任务状态；素材识别、临时目录组装、校验、打包都在这里。

5 步向导（``gui/wizard.py``）改成了「分别上传外观 / 语音」，所以本模块多了一层
**素材组装**：

* 第 1 步解析出 Live2D 的 ``model_root``（含 ``*.model3.json`` 的目录）；
* 第 2 步解析出语音包的 ``voice_root``（含 ``meta.json`` 的目录）；
* 进第 4 步时在 `%TEMP%\\cardstudio-wizard-*` 里拼出打包器要求的单根目录::

      <tmp>/live2d/   ← model_root 的内容
      <tmp>/vits/     ← voice_root 的内容
      <tmp>/persona.txt、<tmp>/lines.json   ← 两个源目录/父目录里找到的可选文件

  复制在后台线程按文件粒度进行（可取消、有字节进度），组装完立刻 ``validate``。

职责划分（与旧版一致，仍然只有这里的变量是事实）：

* 状态源：``appearance / voice / 六个 StringVar / 临时目录 / 三个后台任务``；
* 向导只是视图 + 门禁 + 「多个 model3.json」选择框，从不自己起线程；
* 打包结束（成功）、向导关闭、主窗口退出三处都会清理临时目录。

线程模型沿用旧版：``BackgroundTask`` 子线程 + token 防串结果；取消只是
``threading.Event``，界面绝不 kill 线程。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import traceback
import tkinter as tk
from pathlib import Path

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

VIEW_LABELS = {"auto": "auto 自动", "full": "full 全身", "bust": "bust 半身"}

MODEL3_SUFFIX = ".model3.json"
VOICE_DIR = "vits"
LIVE2D_DIR = "live2d"
VOICE_FILES = ("meta.json", "text2dur.ms", "mel2wav.ms")
G2P_FILES = ("accent_dict.json", "kana_phoneme.json")
PERSONA_FILE = "persona.txt"
LINES_FILE = "lines.json"

LANDING_GUIDE = (
    "点「开始打包」打开 5 步向导：\n"
    "① 上传外观 → ② 上传语音 → ③ 卡片信息 → ④ 检查素材 → ⑤ 打包完成。\n"
    "向导会把两边素材组装到临时目录再打包，源目录不会被改动。\n\n"
    + MINIMAL_TREE
    + "\n\n"
    + MINIMAL_SUMMARY
)


class PrepareCancelled(Exception):
    """用户在组装/校验阶段取消（只用于把取消和真正异常区分开）。"""


# ---------------------------------------------------------------------------
# 素材扫描（纯函数：向导/控制器/测试都能直接用，不碰 Tk）
# ---------------------------------------------------------------------------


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


def open_path_folder(path: str) -> None:
    """在资源管理器里定位产物文件（文件不存在时退回到所在目录）。"""
    try:
        if os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            folder = os.path.dirname(path) or "."
            subprocess.Popen(["explorer", os.path.normpath(folder)])
    except OSError:
        pass


def _read_json(path: Path):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError, UnicodeError):
        return None


def _tree_size(root: Path, *, limit: int = 20000) -> int:
    """目录总字节数；超过 ``limit`` 个文件就提前返回（避免超大目录卡界面）。"""
    total = 0
    count = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                try:
                    total += os.path.getsize(os.path.join(dirpath, name))
                except OSError:
                    continue
                count += 1
                if count >= limit:
                    return total
    except OSError:
        pass
    return total


def _walk_files(root: Path) -> list[tuple[str, str]]:
    """返回 [(绝对路径, 相对路径 posix)]，按相对路径排序（复制顺序稳定）。"""
    files: list[tuple[str, str]] = []
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace("\\", "/")
                files.append((full, rel))
    except OSError:
        pass
    files.sort(key=lambda item: item[1])
    return files


def _model_entries(base: Path) -> list[Path]:
    try:
        return sorted(p for p in base.glob("*" + MODEL3_SUFFIX) if p.is_file())
    except OSError:
        return []


def _subdirs(base: Path) -> list[Path]:
    try:
        return sorted(
            p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
    except OSError:
        return []


def scan_model_candidates(folder: str) -> list[dict]:
    """找 ``*.model3.json``：当前层 → 向下 1 层 → 向上 1 层。

    返回候选列表（可能多个），每项::

        {"selected": 用户选的目录, "root": 要复制进 live2d/ 的目录,
         "entry": model3.json 文件名, "path": 完整路径,
         "label": 相对 selected 的显示路径}

    多个候选时**绝不静默挑**，交给界面弹选择框（实测会挑中 destroy 大破版）。
    """
    try:
        selected = Path(folder)
        if not selected.is_dir():
            return []
    except OSError:
        return []

    levels: list[tuple[Path, list[Path]]] = []
    direct = _model_entries(selected)
    if direct:
        levels.append((selected, direct))
    if not levels:
        for sub in _subdirs(selected):
            entries = _model_entries(sub)
            if entries:
                levels.append((sub, entries))
    if not levels:
        parent = selected.parent
        if parent != selected:
            entries = _model_entries(parent)
            if entries:
                levels.append((parent, entries))

    candidates: list[dict] = []
    for base, entries in levels:
        for entry in entries:
            try:
                label = os.path.relpath(str(entry), str(selected))
            except ValueError:
                label = str(entry)
            candidates.append(
                {
                    "selected": str(selected),
                    "root": str(base),
                    "entry": entry.name,
                    "path": str(entry),
                    "label": label.replace("\\", "/"),
                }
            )
    return candidates


def inspect_model(root: str, entry: str) -> dict:
    """读 model3.json：入口、贴图数、动作数、目录大小、缺失贴图、解析错误。"""
    base = Path(root)
    path = base / entry
    stats = {
        "entry": entry,
        "textures": 0,
        "motions": 0,
        "missing": [],
        "size": 0,
        "error": "",
    }
    data = _read_json(path)
    if not isinstance(data, dict):
        stats["error"] = f"无法解析 {entry}（不是合法 JSON，或文件读不到）"
        stats["size"] = _tree_size(base)
        return stats
    refs = data.get("FileReferences")
    if not isinstance(refs, dict):
        refs = {}
    textures = [item for item in (refs.get("Textures") or []) if isinstance(item, str)]
    stats["textures"] = len(textures)
    stats["missing"] = [item for item in textures if not (base / item).exists()]
    motions = refs.get("Motions")
    if isinstance(motions, dict):
        stats["motions"] = sum(
            len(items) for items in motions.values() if isinstance(items, list)
        )
    stats["size"] = _tree_size(base)
    return stats


def find_voice_root(folder: str) -> tuple[str | None, str]:
    """认两种层级：当前层有 ``meta.json`` → 直接用；否则下一层 ``vits/meta.json``。

    返回 (voice_root, kind)，kind ∈ ``direct / nested / partial / none``。
    """
    try:
        root = Path(folder)
        if not root.is_dir():
            return None, "none"
    except OSError:
        return None, "none"
    if (root / "meta.json").is_file():
        return str(root), "direct"
    nested = root / VOICE_DIR
    if (nested / "meta.json").is_file():
        return str(nested), "nested"
    if any((root / name).is_file() for name in VOICE_FILES):
        return str(root), "partial"
    if any((nested / name).is_file() for name in VOICE_FILES):
        return str(nested), "partial"
    return None, "none"


def _find_pth(folder: Path) -> list[str]:
    found: list[str] = []
    try:
        for item in sorted(folder.glob("*.pth")):
            if item.is_file():
                found.append(item.name)
        for sub in _subdirs(folder)[:8]:
            for item in sorted(sub.glob("*.pth")):
                if item.is_file():
                    found.append(f"{sub.name}/{item.name}")
    except OSError:
        pass
    return found[:6]


def inspect_voice(folder: str) -> dict:
    """检查语音包：三件套、采样率、说话人数、大小、G2P、是否 .pth。"""
    selected = Path(folder) if str(folder).strip() else Path()
    info = {
        "selected": str(selected),
        "root": "",
        "kind": "none",
        "ok": False,
        "missing": list(VOICE_FILES),
        "pth": [],
        "sample_rate": 0,
        "speakers": 0,
        "size": 0,
        "g2p": False,
    }
    try:
        if not selected.is_dir():
            return info
    except OSError:
        return info
    info["pth"] = _find_pth(selected)
    root_str, kind = find_voice_root(folder)
    info["kind"] = kind
    if root_str is None:
        info["kind"] = "pth" if info["pth"] else "empty"
        return info
    root = Path(root_str)
    info["root"] = root_str
    info["missing"] = [name for name in VOICE_FILES if not (root / name).is_file()]
    info["ok"] = not info["missing"]
    info["size"] = _tree_size(root)
    info["g2p"] = all((root / "tts" / name).is_file() for name in G2P_FILES)
    meta = _read_json(root / "meta.json")
    if isinstance(meta, dict):
        sample_rate = meta.get("sample_rate")
        if isinstance(sample_rate, (int, float)) and not isinstance(sample_rate, bool):
            info["sample_rate"] = int(sample_rate)
        speakers = meta.get("speakers")
        if isinstance(speakers, list):
            info["speakers"] = len(speakers)
        count = meta.get("n_speakers")
        if isinstance(count, int) and not isinstance(count, bool):
            info["speakers"] = count
    if not info["ok"] and info["pth"]:
        info["kind"] = "pth"
    return info


# ---------------------------------------------------------------------------
# 打包页
# ---------------------------------------------------------------------------


class PackTab(tk.Frame):
    """打包页：向导入口 + 最近结果 + 任务状态；同时是后台任务的状态机。"""

    HERO_STEPS = (
        ("①", "上传外观"),
        ("②", "上传语音"),
        ("③", "卡片信息"),
        ("④", "检查素材"),
        ("⑤", "打包完成"),
    )

    def __init__(self, master, *, backend, app):
        super().__init__(master, bg=theme.BG)
        self.backend = backend          # 真实核心引擎或 mock_core
        self.app = app                  # 提供 set_status()/samples_dir/smoke/refresh_inspect()

        # ---- 控制器状态 -------------------------------------------------
        self._appearance: dict | None = None
        self._voice: dict | None = None
        self._voice_manual = False
        self._work_dir: str | None = None
        self._work_sig = None

        self._dir_report: dict | None = None
        self._artifact_report: dict | None = None
        self._preparing = False
        self._packing = False
        self._cancel_requested = False
        self._pack_result: dict | None = None
        self._task = None               # 最近一次「组装 + 校验」任务
        self._pack_task = None
        self._post_task = None
        self._seq_validate = 0
        self._seq_pack = 0
        self._seq_post = 0
        self._wizard = None             # 当前打开的 PackWizard（没有则为 None）
        self._prepare_error = ""
        self._pack_attempted = False    # 本次素材是否已尝试过打包（保护进度区文案）
        self._id_auto = True
        self._out_auto = True
        self._suppress_id_trace = False
        self._suppress_out_trace = False
        self._last_artifact = ""

        # ---- 变量（向导与本页共用同一批，保证来回切换不丢输入） ----------
        self.src_var = tk.StringVar()    # 外观目录（第 1 步）
        self.voice_var = tk.StringVar()  # 语音包目录（第 2 步）
        self.id_var = tk.StringVar()
        self.name_var = tk.StringVar()
        self.subtitle_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.view_var = tk.StringVar(value="auto")
        self.out_var = tk.StringVar()

        # 本页只读展示用的镜像（向导改动 → 这里刷新）
        self.summary_vars = {
            key: tk.StringVar(value="—")
            for key in ("src", "voice", "id", "name", "view", "out")
        }
        self.artifact_var = tk.StringVar(value="还没有产物。")

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0, minsize=theme.px(370))
        self.rowconfigure(1, weight=1)

        self._build_hero()
        self._build_issues_card()
        self._build_side_cards()

        self.id_var.trace_add("write", self._on_id_edited)
        self.out_var.trace_add("write", self._on_out_edited)
        self.view_var.trace_add("write", lambda *_a: self._refresh_summary())

        self.issues.set_guide_text(LANDING_GUIDE)
        self._set_cancel_enabled(False)
        self._refresh_summary()
    # ==================================================================
    # 构建：向导入口
    # ==================================================================

    def _build_hero(self) -> None:
        card = widgets.RoundedCard(self, pad=(18, 12))
        card.grid(
            row=0, column=0, columnspan=2, sticky="ew",
            padx=theme.px(12), pady=(theme.px(10), theme.px(10)),
        )
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        head = tk.Frame(body, bg=theme.PANEL)
        head.grid(row=0, column=0, sticky="ew")
        tk.Label(
            head, text="打包角色卡", bg=theme.PANEL, fg=theme.TEXT, font=theme.H1, anchor="w"
        ).pack(side="left")
        tk.Label(
            head,
            text="5 步向导 · 一步一步走到打包成功",
            bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w",
        ).pack(side="left", padx=(theme.px(10), 0), pady=(theme.px(4), 0))

        chips = widgets.ChipFlow(body, surface=theme.PANEL)
        chips.grid(row=1, column=0, sticky="ew", pady=(theme.px(8), 0))
        chips.set_chips(
            [
                {"text": f"{num} {title}", "fg": theme.TEXT_SUB, "fill": theme.PANEL_2}
                for num, title in self.HERO_STEPS
            ]
        )

        actions = tk.Frame(body, bg=theme.PANEL)
        actions.grid(row=2, column=0, sticky="ew", pady=(theme.px(10), 0))
        self.pack_btn = widgets.PrimaryButton(
            actions, text="开始打包", command=self.open_wizard
        )
        self.pack_btn.pack(side="left")
        widgets.GhostButton(
            actions, text="素材清单", command=self._show_guide, height=38
        ).pack(side="left", padx=(theme.px(8), 0))
        tk.Label(
            actions,
            text="向导里分别选外观和语音目录，进第 4 步会自动组装并校验。",
            bg=theme.PANEL, fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w",
        ).pack(side="left", padx=(theme.px(12), 0), pady=(theme.px(6), 0))

    def _build_issues_card(self) -> None:
        card = widgets.RoundedCard(self, pad=(14, 10))
        card.grid(
            row=1, column=0, sticky="nsew",
            padx=(theme.px(12), theme.px(6)), pady=(0, theme.px(12)),
        )
        body = card.body
        body.grid_rowconfigure(1, weight=1)
        body.grid_columnconfigure(0, weight=1)
        widgets.card_title(body, "最近一次校验", "向导第 4 步渲染的就是这份报告").grid(
            row=0, column=0, sticky="w", pady=(0, theme.px(4))
        )
        self._landing_issues = IssuesView(body, context="pack")
        self._landing_issues.grid(row=1, column=0, sticky="nsew")
    def _build_side_cards(self) -> None:
        side = tk.Frame(self, bg=theme.BG)
        side.grid(
            row=1, column=1, sticky="n",
            padx=(theme.px(6), theme.px(12)), pady=(0, theme.px(12)),
        )
        side.grid_columnconfigure(0, weight=1)
        self._build_task_card(side)
        self._build_summary_card(side)

    def _build_task_card(self, parent) -> None:
        card = widgets.RoundedCard(parent, pad=(16, 12))
        card.grid(row=0, column=0, sticky="ew")
        body = card.body
        body.grid_columnconfigure(0, weight=1)

        widgets.card_title(body, "当前任务", "进度 / 取消 / 产物").grid(
            row=0, column=0, sticky="w", pady=(0, theme.px(6))
        )

        self.progress_info = tk.Label(
            body,
            text="尚未开始：点「开始打包」打开向导。",
            bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            anchor="w", justify="left", wraplength=theme.px(300),
        )
        self.progress_info.grid(row=1, column=0, sticky="ew")

        action = tk.Frame(body, bg=theme.PANEL)
        action.grid(row=2, column=0, sticky="ew", pady=(theme.px(8), 0))
        action.grid_columnconfigure(0, weight=1)
        self.progress = widgets.SlimProgress(action, surface=theme.PANEL, height=10)
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(8)))
        self.progress_pct = tk.Label(
            action, text="—", bg=theme.PANEL, fg=theme.TEXT_SUB, font=theme.SMALL,
            width=5, anchor="e",
        )
        self.progress_pct.grid(row=0, column=1, padx=(0, theme.px(8)))
        self.cancel_btn = widgets.GhostButton(
            action, text="取消", command=self.cancel_pack, height=30, padx=14
        )
        self.cancel_btn.grid(row=0, column=2)

        artifact = tk.Frame(body, bg=theme.PANEL)
        artifact.grid(row=3, column=0, sticky="ew", pady=(theme.px(8), 0))
        artifact.grid_columnconfigure(0, weight=1)
        tk.Label(
            artifact, textvariable=self.artifact_var, bg=theme.PANEL,
            fg=theme.TEXT_DIM, font=theme.SMALL, anchor="w", justify="left",
            wraplength=theme.px(300),
        ).grid(row=0, column=0, sticky="ew")
        self.open_folder_btn = widgets.GhostButton(
            artifact, text="打开所在文件夹", command=self.open_artifact_folder, height=30
        )
        self.open_folder_btn.grid(row=1, column=0, sticky="w", pady=(theme.px(6), 0))
        self.open_folder_btn.state(["disabled"])

    def _build_summary_card(self, parent) -> None:
        card = widgets.RoundedCard(parent, pad=(16, 12))
        card.grid(row=1, column=0, sticky="ew", pady=(theme.px(10), 0))
        body = card.body
        body.grid_columnconfigure(1, weight=1)

        widgets.card_title(body, "本次选择", "向导里改的会同步到这里").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, theme.px(6))
        )
        rows = (
            ("外观目录", "src"),
            ("语音包", "voice"),
            ("卡片 ID", "id"),
            ("名字", "name"),
            ("取景", "view"),
            ("输出路径", "out"),
        )
        for index, (caption, key) in enumerate(rows, start=1):
            tk.Label(
                body, text=caption, bg=theme.PANEL, fg=theme.TEXT_DIM,
                font=theme.SMALL, anchor="w",
            ).grid(row=index, column=0, sticky="nw", pady=(theme.px(3), 0))
            tk.Label(
                body, textvariable=self.summary_vars[key], bg=theme.PANEL,
                fg=theme.TEXT_SUB, font=theme.SMALL, anchor="w", justify="left",
                wraplength=theme.px(250),
            ).grid(row=index, column=1, sticky="ew", padx=(theme.px(8), 0), pady=(theme.px(3), 0))

    # ==================================================================
    # 对外接口：向导入口 / 素材选择
    # ==================================================================

    @property
    def is_busy(self) -> bool:
        return bool(
            self._preparing
            or self._packing
            or (self._task and self._task.running)
            or (self._pack_task and self._pack_task.running)
            or (self._post_task and self._post_task.running)
        )

    @property
    def issues(self):
        """校验结果视图：向导开着就用向导第 4 步那份，否则用主窗口那份。

        为什么不两边同时渲染：IssuesView 是逐条建 widget 的，几百条 issue 渲染
        两遍会让主线程卡十几秒（用户实测的「卡死」）。向导开着时主窗口被模态框
        挡住，只渲染向导里那一份；关掉向导时再把最新报告镜像到主窗口一次。
        """
        wizard = self._wizard
        if wizard is not None:
            view = getattr(wizard, "check_view", None)
            if view is not None:
                return view
        return self._landing_issues

    @property
    def landing_issues(self):
        """主窗口那一份（--smoke 的截图/展开需要绕过向导视图时用）。"""
        return self._landing_issues

    @property
    def wizard(self):
        return self._wizard

    @property
    def appearance(self) -> dict | None:
        return self._appearance

    @property
    def voice(self) -> dict | None:
        return self._voice

    @property
    def work_dir(self) -> str | None:
        return self._work_dir

    @property
    def dir_report(self) -> dict | None:
        return self._dir_report

    @property
    def prepare_error(self) -> str:
        return self._prepare_error

    @property
    def is_validating(self) -> bool:
        return bool(self._preparing)

    @property
    def is_packing(self) -> bool:
        return bool(self._packing)

    @property
    def artifact_path(self) -> str:
        return self._last_artifact

    def open_wizard(self, *, step: int = 1) -> None:
        """打开二级向导窗口（已开着就抬到最前）。主按钮与菜单都用它。"""
        wizard = self._wizard
        if wizard is not None:
            try:
                if wizard.winfo_exists():
                    wizard.lift()
                    wizard.focus_set()
                    return
            except tk.TclError:
                pass
            self._wizard = None
        from .wizard import PackWizard

        self._wizard = PackWizard(
            self.winfo_toplevel(), controller=self, app=self.app, start_step=step
        )

    # 兼容旧调用点（菜单原来直接调 choose_folder）
    def choose_folder(self) -> None:
        self.open_wizard(step=1)

    def close_wizard(self) -> None:
        wizard = self._wizard
        if wizard is not None:
            wizard.close(force=True)

    def attach_wizard(self, wizard) -> None:
        self._wizard = wizard

    def detach_wizard(self, wizard) -> None:
        if self._wizard is wizard:
            self._wizard = None
            # 向导在时报告只渲染在向导里（避免同一份报告渲染两遍卡界面）；
            # 关掉向导后把最新报告镜像到主窗口那份，保证「关掉后看得到状态」。
            report = (
                self._artifact_report
                if isinstance(self._artifact_report, dict) and self._artifact_report
                else self._dir_report
            )
            if isinstance(report, dict) and report:
                try:
                    self._landing_issues.set_report(report)
                except tk.TclError:
                    pass

    # ---- 外观 ---------------------------------------------------------

    def look_appearance(self, folder: str) -> list[dict]:
        return scan_model_candidates(folder)

    def apply_appearance(self, candidate: dict) -> None:
        if not isinstance(candidate, dict):
            return
        selected = os.path.normpath(str(candidate.get("selected") or ""))
        root = str(candidate.get("root") or "")
        entry = str(candidate.get("entry") or "")
        if not selected or not root or not entry:
            return
        stats = inspect_model(root, entry)
        self.src_var.set(selected)
        self._appearance = {
            "selected": selected,
            "root": root,
            "entry": entry,
            "label": str(candidate.get("label") or entry),
            "stats": stats,
        }
        if self._id_auto or not self.id_var.get().strip():
            self._set_id(self._slugify(Path(selected).name), auto=True)
        if not self._voice_manual:
            self._voice = self._auto_voice()
            self.voice_var.set(self._voice["selected"] if self._voice else "")
        self._invalidate_material()
        if self._out_auto:
            self._set_output(self.default_output_path(), auto=True)
        self._refresh_summary()
        self._notify("on_material_changed")

    def auto_apply_appearance(self, folder: str) -> tuple[bool, str]:
        """给 smoke/自动化用：多个候选时取排序后第一个（界面上永远弹选择框）。"""
        candidates = self.look_appearance(folder)
        if not candidates:
            self.src_var.set(os.path.normpath(str(folder)))
            self.clear_appearance()
            return False, "没找到 *.model3.json"
        self.apply_appearance(candidates[0])
        return True, ""

    def clear_appearance(self) -> None:
        """选了个没有 model3.json 的目录：清掉旧外观，避免继续用上一轮的选择。"""
        self._appearance = None
        if not self._voice_manual:
            self._voice = None
            self.voice_var.set("")
        self._invalidate_material()
        self._refresh_summary()

    # ---- 语音 ---------------------------------------------------------

    def look_voice(self, folder: str) -> dict:
        return inspect_voice(folder)

    def apply_voice(self, folder: str, scan: dict | None = None) -> None:
        selected = os.path.normpath(str(folder))
        info = dict(scan or inspect_voice(selected))
        info["selected"] = selected
        info["manual"] = True
        self._voice = info
        self._voice_manual = True
        self.voice_var.set(selected)
        self._invalidate_material()
        self._refresh_summary()
        self._notify("on_material_changed")

    def use_auto_voice(self) -> None:
        """回到「用第 1 步目录里的 vits/」这个自动来源。"""
        self._voice_manual = False
        self._voice = self._auto_voice()
        self.voice_var.set(self._voice["selected"] if self._voice else "")
        self._invalidate_material()
        self._refresh_summary()
        self._notify("on_material_changed")

    def auto_voice_source(self) -> dict | None:
        """第 1 步目录（含其父目录）里能自动认出的语音包；没有返回 None。"""
        return self._auto_voice()

    def _auto_voice(self) -> dict | None:
        appearance = self._appearance
        if not appearance:
            return None
        bases: list[Path] = []
        try:
            selected = Path(appearance["selected"])
            root = Path(appearance["root"])
            bases = [selected, root, root.parent]
        except (KeyError, TypeError):
            return None
        candidates: list[Path] = []
        for base in bases:
            if base.name == VOICE_DIR:
                candidates.append(base)
            candidates.append(base / VOICE_DIR)
        seen = set()
        for cand in candidates:
            key = str(cand).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                if (cand / "meta.json").is_file():
                    scan = inspect_voice(str(cand))
                    if scan.get("ok"):
                        scan["selected"] = str(cand)
                        scan["manual"] = False
                        scan["auto"] = True
                        return scan
            except OSError:
                continue
        return None

    def optional_files(self) -> dict:
        """从外观/语音源目录及其父目录里找可选的 persona.txt / lines.json。"""
        roots: list[Path] = []

        def add(path_like) -> None:
            text = str(path_like or "").strip()
            if text:
                roots.append(Path(text))

        if self._appearance:
            add(self._appearance.get("selected"))
            add(self._appearance.get("root"))
        if self._voice:
            add(self._voice.get("selected"))
            add(self._voice.get("root"))
        for path in list(roots):
            try:
                if path.parent != path:
                    roots.append(path.parent)
            except OSError:
                continue

        found: dict[str, str] = {}
        seen: set[str] = set()
        for root in roots:
            try:
                key = str(root.resolve()).lower()
            except OSError:
                key = str(root).lower()
            if key in seen:
                continue
            seen.add(key)
            for target, name in (("persona", PERSONA_FILE), ("lines", LINES_FILE)):
                if target in found:
                    continue
                candidate = root / name
                try:
                    if candidate.is_file():
                        found[target] = str(candidate)
                except OSError:
                    continue
        return found

    def material_sources(self) -> dict:
        """组装临时目录需要的全部输入；不合格时给出人能照着做的原因。"""
        if not self._appearance:
            return {"ok": False, "reason": "还没有选择外观目录（第 1 步）"}
        voice = self._voice or self._auto_voice()
        if not voice or not voice.get("ok"):
            missing = "、".join((voice or {}).get("missing") or [])
            reason = "语音包还缺文件" + (f"：{missing}" if missing else "（第 2 步）")
            return {"ok": False, "reason": reason}
        extra = self.optional_files()

        def dir_mtime(path_like) -> int:
            try:
                return int(os.stat(str(path_like)).st_mtime_ns)
            except OSError:
                return 0

        sig = (
            str(self._appearance.get("root") or ""),
            dir_mtime(self._appearance.get("root")),
            str(self._appearance.get("entry") or ""),
            str(voice.get("root") or ""),
            dir_mtime(voice.get("root")),
            tuple(sorted(extra.items())),
        )
        return {
            "ok": True,
            "appearance_root": str(self._appearance["root"]),
            "voice_root": str(voice["root"]),
            "extra": extra,
            "sig": sig,
            "reason": "",
        }

    # ---- 通用 ---------------------------------------------------------

    def load_folder(self, path: str) -> None:
        """兼容入口：等同于「第 1 步选了这个目录」。"""
        self.auto_apply_appearance(path)

    def apply_smoke_data(
        self,
        *,
        folder: str | None = None,
        voice_dir: str | None = None,
        out_path: str | None = None,
        card_id: str = "minimal",
        name: str = "最小测试卡",
        subtitle: str = "CardStudio 夹具",
        author: str = "CardStudio",
        view: str = "bust",
    ) -> None:
        """--smoke 用：填入一套确定的演示数据（不启动组装/校验，由向导驱动）。"""
        if folder:
            self.auto_apply_appearance(folder)
        if voice_dir:
            self.apply_voice(voice_dir)
        if out_path:
            self._set_output(str(out_path), auto=False)
        self._set_id(card_id, auto=False)
        self.name_var.set(name)
        self.subtitle_var.set(subtitle)
        self.author_var.set(author)
        self.view_var.set(view)
        self._refresh_summary()

    # ==================================================================
    # ID / 输出路径（向导与本页共用的唯一规则）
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
        if os.environ.get("CARDSTUDIO_DEBUG_ID"):
            print(f"[id-debug] set_id={value!r} auto={auto}")
        self._suppress_id_trace = True
        try:
            self.id_var.set(value)
        finally:
            self._suppress_id_trace = False
        self._id_auto = auto
        if self._out_auto:
            self._set_output(self.default_output_path(), auto=True)
        self._refresh_summary()

    def set_output(self, value: str, *, auto: bool = False) -> None:
        """向导「另存为…」/「恢复默认路径」用；与内部 _set_output 同一套规则。"""
        self._set_output(value, auto=auto)
        self._refresh_summary()

    def _set_output(self, value: str, *, auto: bool) -> None:
        self._suppress_out_trace = True
        try:
            self.out_var.set(value)
        finally:
            self._suppress_out_trace = False
        self._out_auto = auto
        self._refresh_summary()

    def default_output_path(self) -> str:
        """默认输出：用户选的素材目录同级 + ``<id>.lcard``。

        临时目录是内部实现，不能把产物默认丢进 %TEMP%；优先用外观目录的父目录，
        没有外观时退回语音目录的父目录。
        """
        source = ""
        if self._appearance:
            source = str(self._appearance.get("selected") or "")
        if not source and self._voice:
            source = str(self._voice.get("selected") or "")
        if not source:
            return ""
        card_id = self.id_var.get().strip() or self._slugify(Path(source).name)
        return str(Path(source).parent / f"{card_id}.lcard")

    def _on_out_edited(self, *_args) -> None:
        if self._suppress_out_trace:
            return
        self._out_auto = False
        self._refresh_summary()

    def _on_id_edited(self, *_args) -> None:
        if self._suppress_id_trace:
            return
        self._id_auto = False
        if self._out_auto:
            self._set_output(self.default_output_path(), auto=True)
        self._refresh_summary()

    def id_problem(self) -> str:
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

    def output_problem(self) -> tuple[bool, str, str]:
        """输出路径自检：(是否阻塞, 说明, 类型)。

        类型：``empty / missing_dir / not_dir / no_access / is_dir / suffix /
        exists / ok``。向导据此显示「创建该目录」按钮，绝不把「目录不存在」
        拖到打包时变成误导性的 E7004。
        """
        value = self.out_var.get().strip()
        if not value:
            return True, "请填写输出文件路径（默认是素材目录同级的 <id>.lcard）", "empty"
        path = Path(value)
        try:
            if path.exists() and path.is_dir():
                return True, "输出路径是一个文件夹，请改成 .lcard 文件名", "is_dir"
            parent = path.parent
            if not str(parent).strip():
                parent = Path(".")
            if not parent.exists():
                return (
                    True,
                    f"输出目录不存在：{parent}（可以点「创建该目录」或换一个位置）",
                    "missing_dir",
                )
            if not parent.is_dir():
                return True, f"输出目录不是文件夹：{parent}", "not_dir"
            if not os.access(str(parent), os.W_OK):
                return True, f"输出目录没有写权限：{parent}", "no_access"
        except OSError as exc:
            return True, f"输出路径无法访问：{exc}", "empty"
        if not value.lower().endswith(".lcard"):
            return False, "将自动补上 .lcard 扩展名", "suffix"
        if path.exists():
            return False, "同名文件已存在，打包时会再确认一次是否覆盖", "exists"
        return False, "", "ok"

    def create_output_dir(self) -> tuple[bool, str]:
        """向导「创建该目录」：建父目录后重新自检。"""
        value = self.out_var.get().strip()
        if not value:
            return False, "还没有填写输出路径"
        parent = Path(value).parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"创建目录失败：{exc}"
        return True, f"已创建目录：{parent}"

    # ==================================================================
    # 组装 + 校验
    # ==================================================================

    def start_validate(self) -> None:
        """向导第 4 步进入 / 点「重新检查」：输入没变就复用组装结果，只重跑 validate。"""
        self.prepare_and_validate(revalidate=True)

    def revalidate(self) -> None:
        self.start_validate()

    def prepare_and_validate(self, *, revalidate: bool = False) -> None:
        if self._preparing or self._packing:
            return
        sources = self.material_sources()
        if not sources["ok"]:
            self._prepare_error = sources["reason"]
            self._dir_report = None
            self.issues.set_guide_text(
                "还不能检查素材：\n\n"
                f"{sources['reason']}\n\n"
                "回第 1 / 2 步把目录补齐后再来。"
            )
            self.app.set_status("暂不能检查素材：" + sources["reason"])
            self._notify("on_prepare_error", sources["reason"])
            return

        # 缓存：外观/语音根目录 + 目录 mtime 没变 → 不重拷 116 MB，只重跑校验。
        same = bool(
            self._work_dir
            and Path(self._work_dir).is_dir()
            and self._work_sig == sources["sig"]
        )
        if same:
            if revalidate or self._dir_report is None:
                self._run_validate_only(sources["sig"])
            else:
                self._notify("on_prepare_done", self._dir_report)
            return

        self.discard_work_dir()
        self._preparing = True
        self._prepare_error = ""
        self._dir_report = None
        self._pack_attempted = False
        self._pack_result = None
        self.issues.set_busy("正在组装素材到临时目录…")
        self.app.set_status("正在准备素材（复制 / 链接到临时目录）…")
        self._set_progress(0, 100, "0%")
        self._set_progress_text("正在准备素材…")
        self._notify("on_prepare_busy", True)

        self._seq_validate += 1
        token = self._seq_validate
        sig = sources["sig"]
        snapshot = {
            "appearance_root": sources["appearance_root"],
            "voice_root": sources["voice_root"],
            "extra": dict(sources["extra"]),
        }

        def worker(progress, is_cancelled):
            return self._assemble_and_validate(snapshot, progress, is_cancelled)

        self._task = BackgroundTask(
            self,
            worker,
            on_progress=self._on_prepare_progress,
            on_done=lambda result: self._on_prepare_done(token, sig, result),
            on_error=lambda exc, tb: self._on_prepare_error(token, exc, tb),
            name="cardstudio-prepare",
        )
        self._task.start()

    def _run_validate_only(self, sig) -> None:
        """复用已组装好的临时目录，只重新跑一次目录校验（不进复制循环）。"""
        work_dir = self._work_dir
        if not work_dir:
            return
        self._preparing = True
        self._prepare_error = ""
        self.issues.set_busy("正在校验组装好的素材…")
        self.app.set_status("正在校验素材…")
        self._set_progress(0, 100, "—")
        self._set_progress_text("正在校验素材（复用上次组装结果）…")
        self._notify("on_prepare_busy", True)

        self._seq_validate += 1
        token = self._seq_validate

        def worker(progress, is_cancelled):
            if is_cancelled():
                raise PrepareCancelled()
            report = self.backend.validate(work_dir, mode="dir")
            return {
                "ok": True,
                "work_dir": work_dir,
                "report": report,
                "bytes": 0,
                "reused": True,
                "linked": 0,
                "copied": 0,
            }

        self._task = BackgroundTask(
            self,
            worker,
            on_done=lambda result: self._on_prepare_done(token, sig, result),
            on_error=lambda exc, tb: self._on_prepare_error(token, exc, tb),
            name="cardstudio-revalidate",
        )
        self._task.start()

    def _assemble_and_validate(self, sources: dict, progress, is_cancelled):
        """后台线程：硬链接（跨卷回落复制）素材 → 校验。失败/取消删掉半成品临时目录。"""
        base = Path(tempfile.mkdtemp(prefix="cardstudio-wizard-"))
        try:
            live2d = base / LIVE2D_DIR
            vits = base / VOICE_DIR
            live2d.mkdir(parents=True, exist_ok=True)
            vits.mkdir(parents=True, exist_ok=True)

            plan: list[tuple[str, Path]] = []
            for src, rel in _walk_files(Path(sources["appearance_root"])):
                plan.append((src, live2d / rel))
            for src, rel in _walk_files(Path(sources["voice_root"])):
                plan.append((src, vits / rel))

            total = 0
            for src, _dst in plan:
                try:
                    total += os.path.getsize(src)
                except OSError:
                    continue
            extra = sources.get("extra") or {}
            for path in extra.values():
                try:
                    total += os.path.getsize(path)
                except OSError:
                    continue
            total = max(total, 1)
            done = 0
            linked = 0
            copied = 0

            for src, dst in plan:
                if is_cancelled():
                    raise PrepareCancelled()
                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        # 同一卷上硬链接是瞬时的，源文件只读、没有副作用；
                        # 跨卷/文件系统不支持时 os.link 抛 OSError，回落真复制。
                        os.link(src, dst)
                        linked += 1
                    except OSError:
                        shutil.copy2(src, dst)
                        copied += 1
                    done += os.path.getsize(src)
                except OSError:
                    # 单个文件失败不静默吞：校验阶段会报出来，这里只保证流程继续。
                    pass
                progress(done, total, os.path.basename(src))

            for name, path in extra.items():
                if is_cancelled():
                    raise PrepareCancelled()
                target = base / (PERSONA_FILE if name == "persona" else LINES_FILE)
                try:
                    os.link(path, target)
                except OSError:
                    try:
                        shutil.copy2(path, target)
                    except OSError:
                        pass

            if is_cancelled():
                raise PrepareCancelled()
            report = self.backend.validate(str(base), mode="dir")
            return {
                "ok": True,
                "work_dir": str(base),
                "report": report,
                "bytes": total,
                "linked": linked,
                "copied": copied,
                "reused": False,
            }
        except BaseException:
            shutil.rmtree(base, ignore_errors=True)
            raise

    def _on_prepare_progress(self, done, total, current) -> None:
        if not self._preparing:
            return
        try:
            done_i = int(done)
            total_i = max(1, int(total))
        except (TypeError, ValueError):
            return
        pct = min(100.0, max(0.0, done_i * 100.0 / total_i))
        self._set_progress(min(done_i, total_i), total_i, f"{pct:.0f}%")
        self._set_progress_text(
            f"正在准备素材：{human_bytes(done_i)} / {human_bytes(total_i)} · 当前：{current}"
        )
        self._notify("on_prepare_progress", done_i, total_i, current)

    def _on_prepare_done(self, token: int, sig, result) -> None:
        if token != self._seq_validate:
            if (
                isinstance(result, dict)
                and result.get("work_dir")
                and not result.get("reused")
                and str(result["work_dir"]) != str(self._work_dir or "")
            ):
                shutil.rmtree(str(result["work_dir"]), ignore_errors=True)
            return
        self._preparing = False
        if not isinstance(result, dict) or not result.get("ok"):
            self._on_prepare_error(token, RuntimeError("组装结果无法识别"), "")
            return
        self._work_dir = str(result.get("work_dir") or "")
        self._work_sig = sig
        report = self._sanitize_report(result.get("report"), self._work_dir)
        self._dir_report = report
        self.issues.set_report(self._dir_report)
        counts = self.issues.counts()
        self._set_progress(100, 100, "100%")
        if result.get("reused"):
            mode = "复用上次组装的临时目录"
        else:
            mode = (
                f"链接 {result.get('linked') or 0} 个 · 复制 {result.get('copied') or 0} 个文件"
                f" · {human_bytes(result.get('bytes') or 0)}"
            )
        self._set_progress_text(
            f"素材已校验：{mode} · "
            f"错误 {counts.get('error', 0)} / 警告 {counts.get('warning', 0)} / "
            f"提示 {counts.get('info', 0)}"
        )
        self.app.set_status(
            f"素材校验完成：{counts['error']} 个错误，{counts['warning']} 个警告，"
            f"{counts['info']} 条提示。"
        )
        self._refresh_summary()
        self._notify("on_prepare_done", self._dir_report)

    @staticmethod
    def _sanitize_report(report, work_dir: str | None) -> dict:
        """把临时目录绝对路径从 issue 文案里抹掉，界面只显示相对路径。

        校验的是 `%TEMP%\\cardstudio-wizard-*`，但用户选的是自己的目录；报告里
        若混进临时路径会让人以为选错了位置。核心引擎本身给的是相对路径，这里
        只做兜底清洗（path / message / hint 三个字段）。
        """
        if not isinstance(report, dict):
            return {}
        base = str(work_dir or "").strip()
        out = dict(report)
        issues = []
        for item in report.get("issues") or []:
            if not isinstance(item, dict):
                continue
            row = dict(item)
            if base:
                for key in ("path", "message", "hint"):
                    value = row.get(key)
                    if not isinstance(value, str) or not value:
                        continue
                    cleaned = value.replace(base + "\\", "").replace(base + "/", "")
                    row[key] = cleaned.replace(base, "")
            issues.append(row)
        out["issues"] = issues
        return out

    def _on_prepare_error(self, token: int, exc: BaseException, tb: str) -> None:
        if token != self._seq_validate:
            return
        self._preparing = False
        self._set_cancel_enabled(False)
        self._set_progress(0, 100, "—")
        cancelled = isinstance(exc, PrepareCancelled) or bool(
            self._task is not None and self._task.cancelled
        )
        if cancelled:
            self._prepare_error = ""
            self._set_progress_text("已取消准备素材。")
            self.issues.set_guide_text("已取消准备素材；回第 4 步可以重新检查。")
            self.app.set_status("已取消准备素材。")
            self._notify("on_prepare_cancelled")
            return
        self._prepare_error = f"{type(exc).__name__}: {exc}"
        print(tb)
        self._set_progress_text(f"准备素材失败：{self._prepare_error}")
        self.issues.set_guide_text(
            "准备素材失败（复制或校验时出错）：\n\n"
            f"{self._prepare_error}\n\n"
            "常见原因：源目录被其它程序占用、磁盘空间不足、临时目录没有写权限。"
        )
        self.app.set_status(f"准备素材失败：{exc}")
        self._notify("on_prepare_error", self._prepare_error)

    def discard_work_dir(self) -> None:
        path = self._work_dir
        self._work_dir = None
        self._work_sig = None
        if path:
            shutil.rmtree(path, ignore_errors=True)

    def _invalidate_material(self) -> None:
        self.discard_work_dir()
        self._dir_report = None
        self._prepare_error = ""
        self._pack_attempted = False
        self._set_progress(0, 100, "—")
        self._set_progress_text("尚未校验：素材已更新，进第 4 步会自动重新组装并检查。")
        self.issues.set_guide_text(LANDING_GUIDE)
        self._notify("on_material_changed")

    # ==================================================================
    # 打包
    # ==================================================================

    def blocking_reason(self) -> str:
        """打包前的最后一道总检（向导第 5 步门禁同源）。"""
        if self._packing:
            return "正在打包…"
        if self._preparing:
            return "正在准备素材…"
        sources = self.material_sources()
        if not sources["ok"]:
            return sources["reason"]
        if not self._work_dir or not Path(self._work_dir).is_dir():
            return "素材还没有组装好，请回第 4 步重新检查"
        if self._dir_report is None:
            return "等待校验结果"
        counts = self.issues.counts()
        if counts.get("error", 0):
            return f"有 {counts['error']} 个错误未解决"
        if self._dir_report.get("ok") is False:
            return "校验未通过"
        if self._dir_report.get("importable") is False:
            return "产物不会被导入"
        if self.id_problem():
            if os.environ.get("CARDSTUDIO_DEBUG_ID"):
                print(
                    f"[id-debug] blocking_reason: id={self.id_var.get()!r} "
                    f"problem={self.id_problem()!r}"
                )
            return "ID 不合法"
        blocking, message, _kind = self.output_problem()
        if blocking:
            return message
        return ""

    def start_pack(self) -> None:
        """真正开始打包（向导第 5 步点「开始打包」时调用）。"""
        if self.is_busy:
            return
        reason = self.blocking_reason()
        if reason:
            self.app.set_status("暂不能打包：" + reason)
            self._set_progress_text("尚未开始：" + reason)
            return

        src = self._work_dir or ""
        out = self.out_var.get().strip()
        if not out.lower().endswith(".lcard"):
            out += ".lcard"
            self._set_output(out, auto=False)

        if os.path.exists(out) and not getattr(self.app, "smoke", False):
            parent = self._wizard or self.winfo_toplevel()
            if not widgets.confirm(
                parent,
                title="覆盖确认",
                message=f"输出文件已存在：\n{out}\n\n要覆盖它吗？",
                yes_text="覆盖",
                no_text="取消",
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
        self._set_cancel_enabled(True)
        self._set_progress(0, 100, "0%")
        self._set_progress_text("正在准备打包…")
        self.app.set_status("正在打包…")
        self._notify("on_pack_started")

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
        self._set_progress(min(done_i, total_i), total_i, f"{pct:.0f}%")
        self._set_progress_text(
            f"已完成 {human_bytes(done_i)} / {human_bytes(total_i)} · 当前：{current}"
        )
        self._notify("on_pack_progress", done_i, total_i, current)

    def _on_pack_done(self, token: int, result) -> None:
        if token != self._seq_pack:
            return
        self._packing = False
        self._set_cancel_enabled(False)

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
            self._pack_failed(
                result.get("error") or "打包失败（核心引擎未给出原因）。",
                result.get("report"),
            )
            return

        out_path = result.get("out_path") or self.out_var.get()
        self._set_progress(100, 100, "100%")
        self._set_progress_text(
            f"打包完成：{human_bytes(result.get('bytes') or 0)} · "
            f"{result.get('entries') or 0} 个条目 · 正在重新校验产物…"
        )
        self.app.set_status(f"打包完成，正在对产物跑一次 .lcard 完整校验：{out_path}")
        self._notify("on_pack_post_validate")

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
        self._set_cancel_enabled(False)
        print(tb)
        if self._cancel_requested:
            self._cancel_requested = False
            self._apply_cancelled_state()
            return
        self._pack_failed(f"打包器内部错误：{type(exc).__name__}: {exc}")

    def _apply_cancelled_state(self) -> None:
        """取消是正常路径：不报错，但如实说明有没有留下半成品文件。"""
        self._packing = False
        self._set_cancel_enabled(False)
        self._set_progress(0, 100, "—")
        out = self.out_var.get().strip()
        leftover = bool(out) and Path(out).exists()
        if leftover:
            text = f"已取消打包：可能留下不完整文件，建议删除 {out}"
        else:
            text = "已取消打包（未生成产物文件）"
        self._set_progress_text(text)
        self.app.set_status("打包已取消。")
        if self._wizard is None:
            self.discard_work_dir()
        self._notify("on_pack_cancelled", out if leftover else "")

    def _on_post_validate_done(self, token: int, report, out_path: str) -> None:
        if token != self._seq_post:
            return
        if not isinstance(report, dict):
            report = {}
        self._artifact_report = report
        self._last_artifact = out_path
        self.issues.set_report(report)
        counts = self.issues.counts()
        result = self._pack_result or {}
        self._set_progress(100, 100, "100%")
        self._set_progress_text(
            f"打包完成：{human_bytes(result.get('bytes') or 0)} · "
            f"{result.get('entries') or 0} 个条目 · {out_path}"
        )
        self.app.set_status(
            f"打包完成：复校 {counts['error']} 个错误 / {counts['warning']} 个警告 / "
            f"{counts['info']} 条提示 —— {out_path}"
        )
        self.artifact_var.set(
            f"{out_path}（{human_bytes(result.get('bytes') or 0)}，"
            f"{result.get('entries') or 0} 个条目）"
        )
        self.open_folder_btn.state(["!disabled"])
        # 需求：关掉向导后主窗口「体检」页要已经是新产物 —— 复校完成就刷新，
        # 不等用户关窗，避免关窗瞬间还在异步体检。
        refresh = getattr(self.app, "refresh_inspect", None)
        if callable(refresh):
            try:
                refresh(out_path)
            except Exception:  # noqa: BLE001 - 刷新失败不影响打包结论
                traceback.print_exc()
        # 打包成功：临时素材目录没用了，立刻清掉（--smoke 的「%TEMP% 无残留」靠它）。
        self.discard_work_dir()
        self._notify("on_pack_result", result, report, out_path, "")

    def _on_post_validate_error(self, token: int, exc: BaseException, tb: str, out_path: str) -> None:
        if token != self._seq_post:
            return
        print(tb)
        self._last_artifact = out_path
        self._set_progress_text(f"打包完成，但产物复校失败：{out_path}")
        self.app.set_status(f"打包完成，但产物复校失败：{exc}")
        self.artifact_var.set(f"{out_path}（复校失败：{type(exc).__name__}）")
        self.open_folder_btn.state(["!disabled"])
        self.discard_work_dir()
        self._notify(
            "on_pack_result", self._pack_result or {}, None, out_path,
            f"{type(exc).__name__}: {exc}",
        )

    def _pack_failed(self, message: str, report=None) -> None:
        self._packing = False
        self._set_cancel_enabled(False)
        self._set_progress(0, 100, "—")
        self._set_progress_text(f"打包失败：{message}")
        self.app.set_status(f"打包失败：{message}")
        if isinstance(report, dict):
            self.issues.set_report(report)
        else:
            self.issues.set_guide_text(
                "打包失败。\n\n"
                f"{message}\n\n"
                "常见原因：素材目录被占用、输出文件没有写权限、磁盘空间不足。"
            )
        if self._wizard is None:
            self.discard_work_dir()
        self._notify("on_pack_failed", message, report)

    def cancel_pack(self) -> None:
        """请求取消打包（向导内容区与主窗口的取消按钮都走这里）。"""
        if not self._packing or self._cancel_requested:
            return
        self._cancel_requested = True
        self._set_cancel_enabled(False)
        self._set_progress_text("正在取消…（等核心引擎处理完当前文件）")
        self.app.set_status("正在取消打包…")
        self._notify("on_pack_cancelling")
        if self._pack_task is not None:
            self._pack_task.cancel()

    # 旧名字：--smoke / 历史代码里用的是 _cancel_pack
    def _cancel_pack(self) -> None:
        self.cancel_pack()

    def cancel_active(self) -> None:
        """关闭向导时调用：打包 → 请求取消；组装 → 请求取消。"""
        if self._packing:
            self.cancel_pack()
        if self._preparing and self._task is not None:
            try:
                self._task.cancel()
            except Exception:  # noqa: BLE001
                pass

    def shutdown(self) -> None:
        """主窗口退出：取消任务并清掉临时目录。"""
        try:
            self.cancel_active()
        except Exception:  # noqa: BLE001
            pass
        self.discard_work_dir()

    # ==================================================================
    # 展示辅助
    # ==================================================================

    def _set_progress_text(self, text: str) -> None:
        try:
            self.progress_info.configure(text=text)
        except tk.TclError:
            pass

    def _set_progress(self, value: float, maximum: float, pct_text: str) -> None:
        try:
            self.progress.set_progress(value, maximum)
            self.progress_pct.configure(text=pct_text)
        except tk.TclError:
            pass

    def _set_cancel_enabled(self, enabled: bool) -> None:
        try:
            self.cancel_btn.state(["!disabled"] if enabled else ["disabled"])
        except tk.TclError:
            pass
        self._notify("on_cancel_state", bool(enabled))

    def _refresh_summary(self) -> None:
        appearance = self._appearance
        voice = self._voice
        self.summary_vars["src"].set(
            (appearance or {}).get("selected") or self.src_var.get().strip() or "—（未选择）"
        )
        if voice:
            prefix = "（自动）" if voice.get("auto") and not voice.get("manual") else ""
            self.summary_vars["voice"].set(
                prefix + (voice.get("selected") or voice.get("root") or "—")
            )
        else:
            self.summary_vars["voice"].set("—（未选择）")
        self.summary_vars["id"].set(self.id_var.get().strip() or "—（空，将用目录名）")
        name = self.name_var.get().strip()
        if name:
            self.summary_vars["name"].set(name)
        elif appearance:
            self.summary_vars["name"].set(f"（留空）{Path(appearance['selected']).name}")
        else:
            self.summary_vars["name"].set("—")
        self.summary_vars["view"].set(
            VIEW_LABELS.get(self.view_var.get(), self.view_var.get() or "auto")
        )
        self.summary_vars["out"].set(
            self.out_var.get().strip() or "—（第 5 步自动生成）"
        )

    def _notify(self, event: str, *args) -> None:
        """把控制器事件推给向导；向导已销毁/抛异常都不能影响主流程。"""
        wizard = self._wizard
        if wizard is None:
            return
        handler = getattr(wizard, event, None)
        if not callable(handler):
            return
        try:
            handler(*args)
        except tk.TclError:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    def _show_guide(self) -> None:
        show = getattr(self.app, "show_guide_dialog", None)
        if callable(show):
            show()

    def open_artifact_folder(self) -> None:
        path = self._last_artifact or self.out_var.get().strip()
        if path:
            open_path_folder(path)

    def current_report(self) -> dict | None:
        return self._dir_report or self._artifact_report


__all__ = [
    "PackTab",
    "human_bytes",
    "open_path_folder",
    "scan_model_candidates",
    "inspect_model",
    "find_voice_root",
    "inspect_voice",
    "ID_RE",
    "RESERVED_IDS",
    "VIEW_HINTS",
    "VIEW_LABELS",
    "LANDING_GUIDE",
    "VOICE_FILES",
    "G2P_FILES",
    "PERSONA_FILE",
    "LINES_FILE",
    "MODEL3_SUFFIX",
]
