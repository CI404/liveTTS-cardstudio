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
| `app.py` | 主窗口、后端选择（core → mock）、高 DPI/中文字体、顶栏（logo + 菜单入口）、`--smoke` |
| `pack_tab.py` | 打包页：自动校验、ID 实时校验、线程打包、字节进度、取消、完成对话框 |
| `inspect_tab.py` | 体检页：inspect、文件信息、解包、`importable`/`ok` 双轨结论 |
| `issues_view.py` | 唯一的 issue 渲染控件（两页共用），error→warning→info / code 升序 / hint 折叠 |
| `widgets.py` | 深色自制控件：RoundedCard / PrimaryButton / GhostButton / Pill / SegmentedTabs / Segmented / SlimProgress / DarkEntry / ChipFlow |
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
冒烟会额外生成 `-startup` / `-hint` / `-legacy` / `-guide` 等变体。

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
- **ID 输入框**：`DarkEntry` 用「1px 描边 Frame + 内嵌 tk.Entry」，聚焦描边变 ACCENT、
  ID 非法时变 ERROR —— ttk.Entry 无法按控件改边框颜色。
- **打包按钮文案固定「开始打包」**：阻塞原因改由下面的进度说明行承载。原来把
  「暂不能打包：有 1 个错误未解决」塞进按钮文字，按钮会被拉宽到 390px 并把旁边的
  校验结果卡挤窄。
- **打包页底部两卡并排**：在 150% DPI（1707×1067 屏幕，客户区只有 990px 高）下，
  四张卡竖直堆叠会把「校验结果」压到只剩 1 行，所以「校验结果」与「输出与操作」
  并排放在底部（阅读顺序仍是 1→2→3→4）。体检页内容较少，仍保持竖排。
- **菜单不用原生 menubar**：Windows 原生菜单栏由系统绘制，`*Menu.background` 对它
  无效，深色界面上会留一条白带；改成顶栏里的「文件 / 帮助」标签 + Tk 弹出菜单
  （Tk 自绘，可完全染深）。菜单项与命令不变。
- **系统对话框仍是浅色**：`messagebox`（关于 / 覆盖确认）与 `filedialog`（选文件夹 /
  另存为）是系统绘制的，Tk 无法染色，只能保持系统外观。
- **标题栏深色在截图里看不到**：用 `DwmSetWindowAttribute(hwnd, 20, ...)` 让 Windows
  标题栏变深色（真实桌面有效），但 `PrintWindow` 取证画的是经典边框，所以
  `gui/_smoke/*.png` 里标题栏仍是白的。
- **中文折行**：`tk.Label` 的 `wraplength` 只在空格处断行，中英混排的长句会出现
  参差的换行（Tk 限制，不是布局 bug）。
- 完成后自动对产物再跑一次 `validate(mode='lcard')`，用「完成」对话框展示三种措辞
  （成功 / 带警告 / 失败），并提供「打开所在文件夹」。
