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
| `app.py` | 主窗口、后端选择（core → mock）、高 DPI/中文字体、顶栏（logo + 菜单入口）、`--smoke` / `--smoke-v3` 与向导驱动 |
| `pack_tab.py` | 打包页（向导入口 + 最近结果）；外观（Live2D / 3D PMX·glTF / 只有语音）/语音识别、临时目录组装（硬链接优先）、校验、Live2D 模型库匹配/绑定、打包、复校、取消 |
| `wizard.py` | 二级向导窗口：顶部横排 5 步步骤条 + 每步内容 + 关闭确认；多个 `model3.json` 的深色选择框；第 4 步「可选：绑定 Live2D 模型」折叠区与结果页「详情」折叠 |
| `inspect_tab.py` | 体检页：inspect、文件信息、解包、`importable`/`ok` 双轨结论 |
| `issues_view.py` | 唯一的 issue 渲染控件（两页共用），error→warning→info / code 升序 / hint 折叠；向导第 4 步用 `compact=True` 把「结论 + 计数 + 三轨 chip」摘要交给调用方摆放（主窗口默认版式不变） |
| `widgets.py` | 深色自制控件：RoundedCard / PrimaryButton / GhostButton / LinkButton / Pill / SegmentedTabs / Segmented / SlimProgress / DarkEntry / ChipFlow / Fold / MessageDialog |
| `mock_core.py` | 与 `core.api` 同签名的假实现（固定报告 + 真实 zip + 真进度/取消）；v3：`fmt=3` 写 `manifest.version=3` / `anim` / `live2dHint` / `report.json` |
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
- 字号层级走 `theme` 的 H1=15 / H2=11 / H3=10 / BODY=10 / SMALL=9（点值，随 DPI 放大）；
  次要文字提亮到 `TEXT_SUB` ≈ 6:1、`TEXT_DIM` ≈ 4.8:1（对 `PANEL` 底），主按钮 hover
  用 `ACCENT_HI`；`LinkButton` 是无底无边的低权重文字按钮（次要操作不抢主按钮）；
- 校验结果的 issue 行 = 左侧 3px 级别色条 + 等宽 code 徽标 + message + path 小字 +
  「展开建议」，hover 整行变 `PANEL_2`，展开的 hint 用左侧细线 + `PANEL_2` 底。

## 打包向导（5 步）

主窗口「打包」页只是入口：点「开始打包」弹出**模态二级窗口**（`Toplevel` +
`transient` + `grab_set`）。顶部只有一条窄顶栏：左边产品名，右边是单行 5 步步骤条
（只有数字圆点 + 短标签，不再在步骤条里重复每步说明）。每步内容是一张大圆角卡片：
先是「第 X 步 · 共 5 步」眉题 + 页面标题 + 一句话说明，再是底色更亮的语义子卡片
（`PANEL_2` + 1px 边框），底部固定「取消（文字链接）/ 提示 / 上一步（描边）/
下一步（唯一主按钮）」。

| 步 | 标题 | 做什么 |
|---|---|---|
| 1 | 上传外观 | 三选一：**Live2D 模型**（选模型目录，容错在当前层 / 下一层 / 上一层找 `*.model3.json`，多个候选弹深色选择框）/ **3D 模型**（选 `.pmx` / `.gltf` / `.glb` 文件，或选含模型的目录，自动取第一个模型）/ **只有语音**（不做外观）。选择器是「主按钮 + 一个小字次要入口」：3D = 「选择模型文件…」+「选择文件夹…」，Live2D = 「选择文件夹…」+「重新识别」，只有语音 = 隐藏选择器、只显示「这张卡不做外观」 |
| 2 | 上传语音 | 主按钮选语音包目录（认 `meta.json` 或下一层 `vits/meta.json`），小字「重新检测」；子卡片里显示采样率/说话人数/大小/G2P；选到 `.pth` 目录时给出转换命令 |
| 3 | 卡片信息 | ID 实时校验、名字（留空用目录名）、副标题/作者 收在子卡片里，取景分段按钮在卡片下方；显示自动带上的 `persona.txt` / `lines.json` |
| 4 | 检查素材 | 后台把素材组装到 `%TEMP%\cardstudio-wizard-*`（同卷硬链接、跨卷复制）→ 带 `fmt` / `pmx` / `live2d_hint` 校验 → 复用 `IssuesView`。版式自上而下 = **结论卡**（结论句 + 错误/警告/提示计数 + 三轨 chip + 一行进度/指引；`IssuesView(compact=True)` 的摘要）→ 检查对象 / 模型概况 / 角色语言行 → 「问题与提示」issue 列表 → 分隔线 → 可选折叠区「绑定 Live2D 模型」；红错锁下一步 |
| 5 | 打包完成 | 摘要子卡片（外观 / 语音 / 卡片 / Live2D 绑定）→ 输出位置（默认素材目录同级 + `<id>.lcard`，目录不存在可一键创建）+「另存为…」→ 字节进度 / 取消打包 → 成功后短暂停留再进结果页 |

状态只有一份：所有输入都绑 `PackTab` 的 `StringVar`，校验/打包/复校任务也都在
`PackTab`，向导只做视图、门禁和选择框；关掉向导再打开输入不丢。打包结束后
（成功）、向导关闭、主窗口退出三处都会清理临时目录。

### 外观类型（v2 / v3 由核心规则决定，界面不提问）

- **Live2D 模型**：走 `core.api.pack(..., fmt="auto", live2d_hint=<由模型目录算出的 hint>)`。
  纯 Live2D 素材今天由 core 的 auto 规则写成 v2（模型内嵌）；将来 auto 改成 v3 时
  自动变成只写 hint、不内嵌模型。临时目录里照旧有 `live2d/`。
- **3D 模型**：`fmt="3"`。PMX 把**绝对路径**传给 `pmx=`，由 core 规划 `pmx/` 重排
  （GUI 不复制 PMX，也不把模型目录拷进临时目录）；glTF/GLB 则把模型所在目录复制进
  临时素材目录的 `model/`，由 core 的 `find_gltf` 识别。贴图引用 / 烘焙文件 /
  `report.json` 都由 core 生成。
- **只有语音**：`fmt="3"`，不复制外观。
- 3D / 只有语音若在第 4 步绑定了 Live2D 模型，`live2d_hint` 取自绑定的模型（可选）。
  绑定变化后会自动重新校验（只重跑 validate，不重拷素材）。

### 第 4 步「角色语言」一行（v2.2）

第 4 步结论卡下方的摘要区（「模型概况」之后）读取 `validate()` 报告里的可选键
`language = {"voice","persona","lines","consistent","declared"}`（仅 v3 卡带；v2 旧卡没有
该键、无语音卡 `voice=None` 时都不显示，兼容旧 core 报告）。按 `consistent` / `voice` 只做展示：

| 报告 | 界面文案 | 颜色 |
|---|---|---|
| 一致且 voice=ja / zh | `语言：中文（voice=zh · 人设=zh · 台词=zh）` / `语言：日语（voice=ja · 人设=ja · 台词=ja）` | `TEXT_SUB` |
| `consistent=False` | `语言不一致：voice=ja · 人设=zh · 台词=zh` | `ERROR`，同页 IssuesView 列出 `E8101`，下一步由错误计数禁用 |
| voice=other | `语言未识别（按 other 处理）` | `WARN`（`W8102` 允许出卡） |

规则判定与校验全在 core（`E8101` / `E8103` / `E8104` / `W8102`），GUI 不重算、不改门禁逻辑；
结果页「详情」折叠里若有 `report.json.language` 也会在第一行显示同一行文案。

### 第 4 步「可选：绑定 Live2D 模型」（默认收起）

- 位于第 4 步问题列表下方（整行可点展开）；收起时只显示一行状态：`已匹配 hk416_src（可信度高）` / `有 N 个候选，点开选择` /
  `没有可信匹配` / `没有绑定`。不填模型库目录就完全跳过，不报错、不挡下一步。
- 展开后可输入 / 选择 Live2D 模型库目录（`live2dkit.scan_library` + `match`，用
  当前卡片 id/name 与 hint 匹配）。只有一个 high/medium 候选时自动选中；多候选、
  low 或用户手选时按用户选择；可点「不绑定」。选中的绑定在打包成功后写进产物
  同目录的 `bindings.json`（`live2dkit.write_bindings` 合并写盘、保留用户手选），
  结果页「详情」上方显示路径。
- 模型库目录会记到 `%APPDATA%\CardStudio\settings.json`（下次打开默认带上）；
  冒烟模式不读不写。匹配/绑定只是可选增强：`live2dkit` 缺失或模型库坏掉都不影响打包。
- 第 4 步还会用 `pmxkit.analyze` 在后台算一份模型概况（顶点/三角面/材质/骨骼/表情、
  贴图解码量、动作覆盖），把 `report.json` 的摘要提前显示出来。

### 结果页

只保留结论（✓ 打包成功 + 一句话）+ 产物信息卡（产物路径一整行；文件大小 / 条目数
并排成两个关键数字；有 Live2D 绑定时显示 `bindings.json` 路径）+ 底部「打开所在文件夹」
（主按钮）与「完成」；模型概况、贴图、动作覆盖、校验计数与提示都收进默认收起的「详情」
折叠。

步骤条：当前 = `ACCENT` 实心圆 + `ACCENT` 标签，已完成 = `OK_BG` 圆 + `ACCENT` 数字，
未开始 = `PANEL_2` 圆 + `TEXT_DIM`；点已完成的圆点可以跳回去改，「上一步」在红错时也可用。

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

# 5) v3 场景（真 core）：3D 模型 Clukay.pmx → 检查 → 打包（v3 卡 + report 摘要），
#    再用 E:\liveTTS\_cards 验证 Live2D 匹配（卡 id hk416 命中 hk416_src + bindings.json）
& $py E:\liveTTS\cardstudio\gui\app.py --smoke --real --smoke-v3
```

截图默认写到 `gui/_smoke/cardstudio-smoke*.png`；用 `--screenshot <path>` 指定主图，
冒烟会额外生成 `-startup` / `-hint` / `-legacy` / `-guide` 等变体。向导模式下
还会生成 `-wizard-step1.png` … `-wizard-step5.png` 与 `-wizard-result.png`
（`--smoke-pack` / `--smoke-cancel` 会自动点「下一步」走到第 5 步）。

`--smoke-v3` 用 `cardstudio-smoke-v3-*` 命名截图（`-wizard-step1` / `-wizard-step4` /
`-wizard-result-details` / `-binding` / `-match-result` 等）。它依赖本机
`F:\MMD\模型\人物\可露凯Q版\Clukay.pmx` 与 `E:\liveTTS\_cards`：缺失时打印
`[smoke] 跳过 v3 场景：…` / `[smoke] 跳过 v3 匹配场景：…` 并继续（退出码仍为 0）。
`--smoke-v3` 的看门狗放宽到 30 秒。

`--smoke-v3`（真 core）在常规 v3 流程与匹配场景之间还会跑 **v2.2 语言用例**：把
`samples/minimal-src` 拷到 `%TEMP%\cardstudio-lang-src-*`，保留日语语音、把 `persona.txt` /
`lines.json` 换成中文，用「只有语音」（v3）走向导到第 4 步，断言报告
`voice=ja persona=zh lines=zh consistent=False`、出现 `E8101`、下一步
`state=('disabled',)`、页面显示 `语言不一致…`，并截 `cardstudio-smoke-v3-language.png`。日志行形如：

```
[smoke] v2.2 语言用例：E8101 voice=ja persona=zh，下一步 state=('disabled',)
[smoke] v2.2 语言页语言行：语言不一致：voice=ja · 人设=zh · 台词=zh
```

同时（存在才做）validate 中文测试卡 `E:\liveTTS\_cards\zh_voice_test_v3.lcard`，打印
`[smoke] v2.2 中文测试卡：语言：voice=zh persona=zh lines=zh consistent=True`。语言用例只在
`%TEMP%` 下造素材，不往 `_cards` 写文件；MOCK 后端不产出语言校验，`--smoke-v3` 不加 `--real`
时打印一行跳过（真数据验收用 `--smoke --real --smoke-v3`）。

冒烟内置看门狗（默认 20 秒；`--smoke-v3` 30 秒）：卡死会打印
`[smoke] WATCHDOG TIMEOUT at step=N` 并以退出码 1 结束，不会挂在那里等外部杀进程。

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

校验/打包只用 `core.api`：`validate(path, mode=, meta=, fmt=, pmx=, live2d_hint=)`、
`pack(src, out, meta=, progress=, cancel=, fmt=, pmx=, live2d_hint=)`、
`hint_from_live2d(model_dir)`、`unpack(lcard, dest)`、`inspect(lcard)`。`pack` 的
`meta` 键按 core docstring 的约定传 `id/name/subtitle/author/view_hint`。报告字段
严格按 SPEC §6.0（`ok/parsable/importable/issues/normalized_manifest`）。
`validate()` 自 v2.2 起可带可选键 `language`（仅 v3 报告）：GUI 只在第 4 步语言行与
结果页「详情」里只读展示，不重算规则；没有该键时走旧路径、不显示语言行。

两个可选依赖直接在 GUI 里按需 import（缺失时降级，不挡打包）：

- `live2dkit`：第 4 步模型库 `scan_library` / `match` / `build_hint` / `write_bindings`；
- `pmxkit`：第 4 步的 3D 模型概况预览（`analyze`）；真正的 report.json 仍由 core 生成。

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
  `vits/ + persona.txt + lines.json`；Live2D 外观另拼 `live2d/`，glTF 外观另拼
  `model/`；PMX 不复制（`pmx=` 传绝对路径，由 core 按引用重排进卡内 `pmx/`）。
  组装输入（外观/语音根目录 + mtime）不变就复用临时目录；只有 `fmt` / `pmx` /
  `hint` / 卡片信息 / 模型库变了时只重跑校验。同卷文件优先 `os.link()`（瞬时、
  源文件只读），跨卷才 `shutil.copy2`。选整个素材根目录（自带 `vits/`）时第 2 步
  自动满足。
- **名字 / 输出默认值**：ID 仍从目录名推（Live2D 选中 `...\xxx\live2d` 时用上一层
  `xxx`；3D 用模型文件名去扩展名）；名字可留空，打包/校验时用同一个默认名字填进
  `meta`（不再让 core 回落到临时目录名）；输出默认在素材目录同级。
- **仍要求语音包**：五步向导第 2 步对所有外观类型都是必需项（纯 3D 无语音的 v3 卡
  目前不在向导覆盖范围内，需要时用 CLI `pack --format 3 --pmx ...`）。
- **模型库目录记忆**：仅 `live2d_library` 写入 `%APPDATA%\CardStudio\settings.json`；
  输出路径 / 其它输入在本次会话内关掉向导再打开仍保留（不跨进程持久化）。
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
