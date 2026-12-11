# CardStudio GUI（T3）

Windows 桌面图形界面（Python 3.12 + 仅标准库 tkinter），把素材文件夹打包成
LiveTTS 可导入的 `.lcard`。行为以 `../SPEC.md` 为唯一事实源。

## 运行

```powershell
$py='D:\VITS更新计划\4_训练工具\vits-upgrade\.venv\Scripts\python.exe'
& $py E:\liveTTS\cardstudio\gui\app.py
```

`core/` 可用时使用真实 `core.api`；不可用（或正在被 core-engine 写入）时自动
回落到 `mock_core.py`，并在标题栏与右上角标注 **MOCK**。

## 文件

| 文件 | 职责 |
|---|---|
| `app.py` | 主窗口、后端选择（core → mock）、高 DPI/中文字体、顶栏（logo + 菜单入口）、`--smoke` 与向导驱动 |
| `pack_tab.py` | 打包页（向导入口 + 最近结果）；外观/语音识别、临时目录组装（硬链接优先）、校验、打包、复校、取消 |
| `wizard.py` | 二级向导窗口：顶部横排 5 步步骤条 + 每步内容 + 关闭确认；多个 `model3.json` 的深色选择框 |
| `inspect_tab.py` | 体检页：inspect、文件信息、解包、`importable`/`ok` 双轨结论 |
| `issues_view.py` | 唯一的 issue 渲染控件（两页共用），error→warning→info / code 升序 / hint 折叠 |
| `widgets.py` | 深色自制控件：RoundedCard / PrimaryButton / GhostButton / Pill / SegmentedTabs / Segmented / SlimProgress / DarkEntry / ChipFlow / MessageDialog |
| `mock_core.py` | 与 `core.api` 同签名的假实现（固定报告 + 真实 zip + 真进度/取消） |
| `tasks.py` | `BackgroundTask`：子线程 + queue + `after(80)` 轮询，主线程只刷 UI |
| `theme.py` | 深色色板（唯一色源）、中文字体、DPI 缩放、ttk 深色滚动条 |
| `guide.py` | SPEC §8 目录树与准备要点（界面引导文案的唯一来源） |
| `screenshot.py` | ctypes + GDI + zlib 纯标准库窗口截图（冒烟用） |
| `_smoke/` | 冒烟生成的截图与演示产物（可随时删除） |

## 界面主题（深色）

配色与 `../tools/icon-src.png` 同源（深 navy 底 + 薄荷绿点缀），全部定义在
`theme.py`，页面里不写色值。视觉上：

- 顶部一条 56px 顶栏（图标 + 标题 + 菜单入口 + 引擎徽标），下面两段式页签；
- 内容区是圆角卡片（`RoundedCard`），卡片内 padding 走 `theme.px()`，高 DPI 同步放大；
- 按钮/进度条/输入框/徽标/pill 全部自绘（Canvas `create_polygon(smooth=True)`），
  ttk 只留滚动条并用 `ttk.Style` 的 clam 主题染深；
- 校验结果的 issue 行 = 左侧 3px 级别色条 + 等宽 code 徽标 + message + path 小字 +
  「展开建议」，hover 整行变 `PANEL_2`，展开的 hint 用左侧细线 + `PANEL_2` 底。

## 打包向导（5 步）

主窗口「打包」页只是入口：点「开始打包」弹出**模态二级窗口**（`Toplevel` +
`transient` + `grab_set`），顶部是常驻的横排步骤条，内容是逐步向导：

| 步 | 标题 | 做什么 |
|---|---|---|
| 1 | 上传外观 | 选 Live2D 模型目录；容错在当前层 / 下一层 / 上一层找 `*.model3.json`，多个候选弹深色选择框，绝不静默挑 |
| 2 | 上传语音 | 选语音包目录（认 `meta.json` 或下一层 `vits/meta.json`）；显示采样率/说话人数/大小/G2P；选到 `.pth` 目录时给出转换命令 |
| 3 | 卡片信息 | ID 实时校验、名字（留空用目录名）、副标题/作者、取景；显示自动带上的 `persona.txt` / `lines.json` |
| 4 | 检查素材 | 后台把两边素材组装到 `%TEMP%\cardstudio-wizard-*`（同卷硬链接、跨卷复制）→ 复用 `IssuesView` 显示报告；红错锁下一步，「上一步」始终可用 |
| 5 | 打包完成 | 选输出位置（默认素材目录同级 + `<id>.lcard`，目录不存在可一键创建）→ 字节进度 / 取消 → 成功后短暂停留再进结果页 |

状态只有一份：所有输入都绑 `PackTab` 的 `StringVar`，校验/打包/复校任务也都在
`PackTab`，向导只做视图、门禁和选择框；关掉向导再打开输入不丢。打包结束后
（成功）、向导关闭、主窗口退出三处都会清理临时目录。

步骤条：已完成 = `ACCENT` 实心圆，当前 = `ACCENT` 描边环，未开始 = `LINE` 描边 +
`TEXT_DIM`；点已完成的圆点可以跳回去改，「上一步」在红错时也可用。

## 冒烟（无人值守，都是退出码 0 为通过）

```powershell
$py='D:\VITS更新计划\4_训练工具\vits-upgrade\.venv\Scripts\python.exe'

# 1) 默认：MOCK 数据（1 错误 / 2 警告 / 1 提示），两页 + 旧卡双轨 + 指南 + 截图
& $py E:\liveTTS\cardstudio\gui\app.py --smoke

# 2) MOCK 打包全流程（clean 情景自动启用）：进度、复校、完成对话框
& $py E:\liveTTS\cardstudio\gui\app.py --smoke --smoke-pack

# 3) 打包中途取消（真 core 时会用带 600 个 64KB 文件的临时素材，确保来得及取消）
& $py E:\liveTTS\cardstudio\gui\app.py --smoke --smoke-cancel

# 4) 真数据（core 已就绪）：inspect samples/minimal.lcard 并渲染
& $py E:\liveTTS\cardstudio\gui\app.py --smoke --real
```

截图默认写到 `gui/_smoke/cardstudio-smoke*.png`；用 `--screenshot <path>` 指定主图，
冒烟会额外生成 `-startup` / `-hint` / `-legacy` / `-guide` 等变体。向导模式下
还会生成 `-wizard-step1.png` … `-wizard-step5.png` 与 `-wizard-result.png`
（`--smoke-pack` / `--smoke-cancel` 会自动点「下一步」走到第 5 步）。

冒烟内置 20 秒看门狗：卡死会打印 `[smoke] WATCHDOG TIMEOUT at step=N` 并以退出码 1
结束，不会挂在那里等外部杀进程。

`--scenario demo|clean` 只在 MOCK 下生效：`demo` 是故意带 1 个错误的演示数据，
`clean` 是 0 错误的可打包数据。

### 给使用手册拍「干净」截图

手册的图**不能带 MOCK 徽标 / `(MOCK)` 标题**，所以一律用 `--real` 跑，并且用
`--screenshot` 直接指定手册里的文件名（`docs/images/` 那套名字只是拷贝目标，
本仓库不在 gui 之外的目录写文件）：

```powershell
& $py gui\app.py --smoke --real --screenshot gui\_smoke\pack-ok.png   # -> pack-ok / -startup / -legacy / -guide
& $py gui\app.py --smoke --real --smoke-cancel                        # -> cardstudio-smoke-cancel*.png
```

「打包中」那张要特别处理：真 core 打 `samples/minimal-src`（5 KB）只要几十毫秒，
而 UI 的进度轮询是 80ms 一次，等不到中间态。做法是**临时造一份 40MB 级素材**
（`%TEMP%` 下复制 minimal-src，把 `vits/text2dur.ms`、`vits/mel2wav.ms` 撑到 21MB；
不要动 `.moc3`，否则会触发 W4002「moc3 文件头不是 MOC3」警告），再在驱动脚本里
给 `backend.pack` 的 `progress` 回调加一点节流 sleep —— 打包本身仍是真实的
`core.api.pack`，只是让进度中间态可截；截到就取消节流。跑完删掉临时目录。

## 与 core 的耦合点（不要各自另写一套）

只用 `core.api` 的四个函数：`validate(path, mode=...)`、`pack(src, out, meta=,
progress=, cancel=)`、`unpack(lcard, dest)`、`inspect(lcard)`。`pack` 的 `meta` 键按
core docstring 的约定传 `id/name/subtitle/author/view_hint`。报告字段严格按
SPEC §6.0（`ok/parsable/importable/issues/normalized_manifest`）。

所有阻塞调用都走 `BackgroundTask`（子线程），Tk 主线程只处理队列消息；取消只设置
`threading.Event`，由核心引擎轮询，界面不 kill 线程。

## 已知取舍

- **自绘而不是 ttk**：深色主题下 ttk 的边框/方角/渐变由系统主题画死（vista 主题
  在深色底上就是「灰盒子」），所以按钮、页签、进度条、卡片、输入框、徽标全部自绘；
  ttk 只保留滚动条（`ttk.Style` 的 clam 主题可逐项染色）。
- **Pill / 按钮的内缩绘制**：`Canvas` 的 `smooth=True` 样条在圆角处会外溢 1~2px，
  而 Canvas 会硬裁自己的边界（胶囊看起来像被削平）。所以多边形绘制统一向内缩
  `theme.px(2)`、`_sync_width()` 把这段余量补回去，并用实际宽度（不是
  `max(实际, 请求)`）绘制；被容器压窄时文字用 `fit_text()` 截断加 `…`。
- **深色模态对话框**：向导的关闭确认、覆盖确认、关于框都用 `widgets.MessageDialog`
  （`RoundedCard` + 主题色 + 严格 grab 交接），不再用系统 `messagebox`——后者是
  白标题栏 + 灰底，压在深色向导上非常刺眼。
- **全局 grab 只有一个**：向导持有 grab 时，多模型选择框先接管、关闭时把 grab
  还给向导；任何 `grab_release` 都只在自己持有 grab 时调用（Tk 的 grab 不按窗口
  计数，乱释放会让整个应用收不到鼠标事件）。
- **窗口先隐藏再定位**：`withdraw()` → 构建/布局 → `winfo_reqwidth/reqheight`
  定尺寸 → 居中并夹到屏幕内 → `deiconify()`，避免窗口先出现在左上角再跳。
- **ID 输入框**：`DarkEntry` 用「1px 描边 Frame + 内嵌 tk.Entry」，聚焦描边变 ACCENT、
  ID 非法时变 ERROR —— ttk.Entry 无法按控件改边框颜色。
- **打包页变成入口页**：原来的「一页填完」拆成向导；主窗口保留「最近一次校验」
  （三轨结论 + 计数 + issue 列表）与「当前任务」（进度 / 取消 / 产物 / 打开文件夹），
  关掉向导后仍然看得到状态。向导开着时 issue 只在向导第 4 步渲染一份，关窗时再
  镜像到主窗口——同一份几百条的报告渲染两遍会把主线程卡十几秒。
- **素材组装**：打包器只接受一个源目录，所以第 4 步在 `%TEMP%` 里拼
  `live2d/ + vits/ + persona.txt + lines.json`；外观/语音根目录 + 目录 mtime 不变
  就复用缓存只重跑校验。同卷文件优先 `os.link()`（瞬时、源文件只读），跨卷才
  `shutil.copy2`。选整个素材根目录（自带 `vits/`）时第 2 步自动满足。
- **菜单不用原生 menubar**：Windows 原生菜单栏由系统绘制，`*Menu.background` 对它
  无效，深色界面上会留一条白带；改成顶栏里的「文件 / 帮助」标签 + Tk 弹出菜单
  （Tk 自绘，可完全染深）。
- **系统文件选择框仍是浅色**：`filedialog`（选目录 / 另存为）是系统绘制的，Tk 无法
  染色，只能保持系统外观；它作为模态子窗口盖在向导上，不会切到向导内容。
- **标题栏深色在截图里看不到**：用 `DwmSetWindowAttribute(hwnd, 20, ...)` 让 Windows
  标题栏变深色（真实桌面有效），但 `PrintWindow` 取证画的是经典边框，所以
  `gui/_smoke/*.png` 里标题栏仍是白的。
- **中文折行**：`tk.Label` 的 `wraplength` 只在空格处断行，中英混排的长句会出现
  参差的换行（Tk 限制，不是布局 bug）。
- 打包成功后自动对产物再跑一次 `validate(mode='lcard')`，结果页展示产物路径/体积/
  条目数，并提供「打开所在文件夹」；「体检」页在复校完成时已同步为新产物。
