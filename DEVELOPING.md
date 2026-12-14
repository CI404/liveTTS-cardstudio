# 开发说明

面向维护者。用户向的说明在 [README.md](README.md)，完整手册在 [docs/MANUAL.md](docs/MANUAL.md)。

## 目录结构

```text
├── README.md          用户向门面
├── DEVELOPING.md      本文件
├── SPEC.md            打包契约：101 个错误码、校验规则、格式版本兼容、已知的 App 侧缺陷
├── cli.py             命令行入口（validate/pack/unpack/inspect/match-live2d）
├── pmxkit/            PMX 解析 + 语义骨/表情映射 + 四个烘焙 JSON
│   ├── pmx.py             PMX 2.0/2.1 二进制解析
│   ├── semantic.py        语义骨映射（从自研引擎 mmd-standard.js 移植）
│   ├── morph.py           语义表情组（从 mmd-expression.js 移植）
│   ├── textures.py        贴图尺寸 / bytesDecoded / 缺失
│   └── bake.py            组装 rig/expressions/materials/idle
├── live2dkit/         Live2D 模型库扫描与匹配（models.json / bindings.json）
├── core/              纯逻辑，无界面依赖
│   ├── api.py             对外只暴露 5 个函数
│   ├── constants.py       契约常量（对应 SPEC 附录 A）
│   ├── errors.py          错误码 → 级别 / 文案 / 修复建议
│   ├── rules.py           96 条规则，每条一个 check_XXXX 函数
│   ├── manifest.py        v1 无语音 / v1 带语音 / v2 三种归一化，以及 v2 构建
│   ├── container.py       手工构造 ZipInfo 的读写，含反斜杠 / 目录条目 / zip64 自检
│   ├── validate.py        按 SPEC §6.4 的顺序编排，收集全部问题后一次返回
│   ├── pack.py            打包，含运行时可用的目录布局与 lines 镜像
│   └── unpack.py          解包，含 zip 路径穿越防护
├── gui/               tkinter 界面
│   ├── app.py             主窗口、后端切换、--smoke 自测入口
│   ├── widgets.py         自绘控件（圆角卡片、按钮、进度条等）
│   ├── pack_tab.py        打包页
│   ├── inspect_tab.py     体检页
│   ├── issues_view.py     唯一渲染校验结果的地方
│   ├── theme.py           唯一的色板来源
│   └── mock_core.py       同签名的假后端，core 不可用时降级
├── tests/             222 个 unittest，不依赖 pytest
├── samples/           24 个夹具：12 张 .lcard（含 9 个反例）+ 一个最小素材目录
├── docs/              用户手册、错误码速查、界面截图
├── tools/             构建脚本、图标、版本资源
└── 可执行文件/         本地产物，不进 git（见 .gitignore）
```

## 构建

需要 Python 3.10 以上（开发时用 3.12.10）。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_exe.ps1
```

脚本按顺序做五件事：检查环境 → 重建图标 → 跑 222 个测试 → 打 onedir → 清理中间产物并写
`build\BUILD-INFO.txt`（版本、sha256、体积、耗时）。

两个和 Windows 相关、踩过的坑：

**执行策略。** 本机是 `RemoteSigned`，直接 `.\tools\build_exe.ps1` 会被拒绝执行（未签名），
必须加 `-ExecutionPolicy Bypass`。用户侧不受影响，他们双击的是 exe。

**`.ps1` 必须 UTF-8 带 BOM。** PowerShell 5.1 读无 BOM 的脚本会按 GBK 解码，脚本里的中文变乱码。
表现出来很像环境问题：`messages.txt` 里的中文路径找不到，Python 于是回落到 PATH 上的
应用商店存根，接着报「PyInstaller not importable」。实际只是编码。用外部工具改过 `.ps1`
之后，确认首三字节是 `EF BB BF`。

### Python 解释器怎么找

`tools\messages.txt` 里的 `cfg.python` 是本机推荐值。它不存在时脚本回落到 PATH 上的 `python.exe`；
两者都没有会在环境检查阶段明确报错。换机器不用改文件。

项目根（`cfg.root`）留空时按「脚本所在目录的上一级」推导，所以整个仓库可以随便换路径。

### 为什么不打包单文件版

构建脚本目前仍会顺带产出 `build\onefile\CardStudio.exe`，但不对外分发，理由有四条：

1. **中文路径下起不来。** 放在 `D:\我的工具\CardStudio.exe` 这类路径时，双击无窗口、
   连日志都不写（进程没进到应用代码）；同一个路径下 onedir 正常。推测与 bootloader
   先解压到 `%TEMP%` 再自举的路径处理有关，没有深究。
2. 它是双进程（引导进程 + 真身进程），结束方式不对会在屏幕上留下看不见的窗口。
3. 冷启动比 onedir 慢约三倍，每次启动都要先解压 11 MB 到 `%TEMP%`。
4. 自解压特征容易被杀软启发式误报。

需要单文件形态时再单独测，不要直接沿用。

**另外**：在带受限 ACL 的目录（如 DSH 工作区）里运行 onefile 会直接失败——
`Could not create temporary directory!`，且该 exe 在工作区内连写 `%TEMP%` 都会被拒。
所以 onefile 用完即删，onedir 也要拿到工作区外（或普通目录）再跑。

## 测试

```powershell
python -m unittest discover -s tests -v
```

556 个用例（含 v3 的 136 个、pmxkit 53、live2dkit 69、语言 62）。覆盖范围：

- `test_samples.py` 逐个夹具对期望错误码（反斜杠、路径穿越、非法 id、缺贴图…）
- `test_roundtrip.py` 打包 → 校验 → 解包 → 逐文件哈希比对
- `test_container.py` 用 `ZipInfo.orig_filename` 自检反斜杠、目录条目、zip64
- `test_rules_coverage.py` 96 条规则逐条断言
- `test_manifest.py` v1 / v2 归一化
- `test_cli.py` 四个子命令、四种退出码、非 TTY 下的 UTF-8 输出

### 界面自测

```powershell
python gui\app.py --smoke --real                 # 真引擎，产出四张截图
python gui\app.py --smoke --real --smoke-pack    # 加打包全流程
python gui\app.py --smoke --real --smoke-cancel  # 加取消路径
python gui\app.py --smoke                        # MOCK 后端
```

`--smoke` 的日志文本是**对外契约**：`tools\smoke_exe.ps1` 依赖
`[smoke] 打包页：错误 N / 警告 N / 提示 N`、`[smoke] SMOKE OK`、`backend=…` 这些字符串，
以及 `gui\_smoke\cardstudio-smoke*.png` 的文件名前缀。改界面时不要动它们。

### EXE 冒烟

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\smoke_exe.ps1 -Mode onedir -Timing
```

把 exe 复制到临时目录、清空 PATH（只留 `System32;C:\Windows`）证明不需要 Python，跑四个场景，
最后断言没有残留进程。

## 命令行

```powershell
python cli.py validate 某张卡.lcard --json
python cli.py pack 素材目录 -o 输出.lcard --id x --name 名字
python cli.py unpack 某张卡.lcard -d 解包目录
python cli.py inspect 某张卡.lcard
```

退出码 `0` 通过 / `1` 有错误 / `2` 参数错 / `3` 读写失败。
非 TTY（管道、重定向）时输出强制 UTF-8，交互式保留系统编码。

## 已知缺口：语音模型的内容没人验证

`I5001` 只提示「只校验存在性/大小」，这句话的后果比听起来严重：

实测把一个 Live2D 的 `.moc3` 复制两份改名成 `text2dur.ms` / `mel2wav.ms`，再手写一份只填必填字段的
`meta.json`，结果是**校验通过、可导入=是、打包成功**，产出的 `.lcard` 到手机上必然崩。

原因是解析 MindSpore Lite 格式要引 ms-lite 的运行时，与「纯标准库」的约束冲突，当前选择是不做。
但这个缺口可以廉价收窄：

- 加大小下限。真实产物是 `text2dur.ms` 28,114,480 B、`mel2wav.ms` 92,784,488 B，量级差得很远，
  设一个 1 MB 的下限就能挡掉绝大多数误操作
- 把 `I5001` 从提示升级成警告，让它在统计里可见，而不是混在一堆蓝色提示里

两条都还没做。

## 发版

`可执行文件/` 在 `.gitignore` 里，所以二进制不进仓库。发版流程：

1. 构建，确认 `build\BUILD-INFO.txt` 里的测试结果和 sha256
2. 把 `build\onedir\CardStudio\` 整个目录打成 zip
3. 在 Releases 里新建 tag，附上 zip 和 `SHA256SUMS.txt`

`SPEC.md` 里会引用一份外部文档 `LCARD_FORMAT.md`（LiveTTS App 侧的旧格式规范），
它不属于本工具、没有随仓库分发。看 SPEC 时忽略 `DOC:§n` 这类引用即可，
两者不一致的地方 SPEC 附录 B 已经逐条列出来了。
