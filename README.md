# CardStudio · 角色卡打包工具

> 把一个素材文件夹（Live2D 模型、VITS 语音包、人格文本、台词表）打成一个 `.lcard`，
> 让 LiveTTS 在手机上一键导入。纯本地处理，不联网；目标机器不需要装 Python。

## 下载

去 [Releases](../../releases) 拿 `CardStudio-1.0.0-win64.zip`，解压后双击 `CardStudio.exe`。

**整个文件夹一起拷，别只把 exe 拿出来。** 真正的运行时在同目录的 `_internal\` 里，
exe 单独存在会启动失败。

## 为什么需要它

LiveTTS 的角色卡就是一个 zip：根目录放 `manifest.json`，里面记着外观、语音、人格、台词
各自在包内的位置。手工压这个 zip 几乎一定会出错，而且错法都很隐蔽：

- `manifest.json` 被放进了子文件夹 —— App 只认根目录，直接判为无效卡
- 语音包少拷了 `mel2wav.ms` —— 90 MB 的大文件最容易漏，漏了就是导入失败
- Live2D 的 `model3.json` 里写的是相对路径，贴图目录被改了名 —— 外观直接坏掉
- 台词表 `lines.json` 放在根目录 —— **这个坑最阴：能导入成功，但台词永远是空的**，
  因为 App 运行时只读 `<voice.dir>/lines.json`

CardStudio 把这堆规则做成 101 条可解释的检查。每条都告诉你：哪个文件、为什么不行、怎么补。

## 怎么用

打开后是「打包」页：

1. **选择文件夹** —— 选你的素材目录。不要求已经有 `manifest.json`，程序自己生成。
2. **填卡片信息** —— `ID` 会按目录名自动生成（小写字母、数字、`_`、`-`，32 字以内），
   名字可以留空，留空就用目录名。
3. **看校验结果** —— 没有红色错误就能打包。按钮下面那行会一直写着当前是什么状态。
4. **开始打包** —— 选个输出位置，几秒钟出结果。打包完会自动把产物再校验一遍。

大卡（100 MB 级）打包时进度条按字节走，随时可以取消，取消不会留下半截文件。

## 校验结果的三条结论

面板上有三个并列的结论，看起来像重复，其实是三件不同的事：

| 结论 | 含义 | 不成立时 |
|---|---|---|
| 可解析 `parsable` | zip 结构和 `manifest.json` 能读懂 | 文件坏了，或者根本不是卡 |
| 校验 `ok` | 没有错误级问题 | 有红色错误，按列表逐条修 |
| 可导入 `importable` | **当前版本的 LiveTTS 会不会收下它** | 结构完整，但 App 会拒绝导入 |

第三条是分开的，因为 App 的规则比格式本身更严。举例：早期版本的卡可能没有语音，
格式上合法，但现在的 App 一律要求自带语音 —— 这种卡会显示「结构完整，但当前 App 版本会拒绝导入」，
用「打包」页重新打一遍就能修好。

## 素材准备

Live2D 只支持 `.model3.json` 这一套（`.moc3` + 贴图 + 动作 + 物理），
语音要已经转好的 MindSpore Lite 文件（`.ms`）加 `meta.json`。这两部分的来源不在本工具范围内。

最小要求：

```text
我的角色/
├── persona.txt        可选，人格文本
├── lines.json         可选，专属台词
├── live2d/            强烈建议
│   ├── xxx.model3.json    必需
│   ├── xxx.moc3           必需
│   ├── textures/...       必需，路径以 model3.json 为准
│   └── motions/...        被引用则必需
└── vits/              必需
    ├── meta.json          必需
    ├── text2dur.ms        必需
    ├── mel2wav.ms         必需
    └── tts/...            G2P 数据，建议带上
```

界面里点「素材清单」能看到同样的目录树，还附了准备要点和常见失败对照。

有两条硬性限制值得先说清楚：

- **素材文件名必须是英文或数字。** 含中文会报 `E7002`。原因是 Live2D 按文件名引用贴图，
  改名就得连带重写 `model3.json` 里所有引用；本版宁可明确报错，也不悄悄产出一张外观坏掉的卡。
- **Live2D 目录整棵复制，不要重命名或压平目录结构。** `xxx.4096/` 这种自定义贴图目录名
  是合法的（HK416 的卡就是这样），一旦改名，引用就断了。

## 打出来的卡怎么用

把 `.lcard` 放进手机的 `Download/com.livetts.app/cards/`（数据线拷或文件管理里放），
然后在 LiveTTS 的「角色卡」页 →「角色卡库」→「同步全部」，回到列表选中新卡。

目录名是 `com.livetts.app`，不是 `LiveTTS`。首次启动 App 时会由系统分配并创建这个目录。

## 命令行

不想开界面时也能用（需要本机有 Python）:

```powershell
python cli.py validate 某张卡.lcard          # 只校验，加 --json 拿结构化结果
python cli.py pack 素材目录 -o 输出.lcard --id mycard --name 我的角色
python cli.py unpack 某张卡.lcard -d 解包目录
python cli.py inspect 某张卡.lcard           # 只体检，不落盘
```

退出码：`0` 通过、`1` 有错误、`2` 参数错、`3` 读写失败。

## 自己构建

需要 Python 3.10 以上。构建脚本会先跑一遍回归测试，再打 EXE。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\build_exe.ps1
```

一句话提醒：`.ps1` 是 UTF-8 带 BOM 保存的，PowerShell 5.1 读无 BOM 的脚本会把中文按 GBK 解，
症状是脚本里的中文路径找不到、或者 Python 回落到应用商店的存根。改过脚本后确认首三字节是 `EF BB BF`。

更多细节（目录结构、测试、打包机制的坑）见 [DEVELOPING.md](DEVELOPING.md)。

## 已知限制

- 外观只支持 Live2D。`vrm` / `gltf` / `spine` 在格式里留了位置，当前会被拒。
- 不转换模型。`.pth → .ms` 是另一条链路，本工具只接受已经转好的文件。
- 系统对话框（选文件夹、另存为、关于）由 Windows 绘制，深色主题盖不到它们。
- 不支持批量，一次一张卡。
- 界面截图里的标题栏可能是浅色的 —— 那是截图工具的限制，真实桌面是深色。

## 许可

Copyright (C) 2026 CI404

本程序以 **GNU 通用公共许可证第 3 版（GPL-3.0）** 发布，全文见 [LICENSE](LICENSE)。

简单说这意味着你可以：自由使用、修改、再分发，也可以收费分发。但有两件事必须做到 ——
分发时一并给出源码（或给出获取地址），以及你修改后的版本同样要按 GPL-3.0 开源。
换句话说，你可以拿它做生意，但不能把它改成闭源软件再卖。

EXE 里打包了 Python、Tcl/Tk 等第三方组件，它们各有各的许可，**不受 GPL-3.0 约束**，
清单见 [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt)。附带一提：PyInstaller 的
bootloader 有特殊例外条款，用它的程序不会被传染成 GPL —— 这里的 GPL-3.0 是刻意选择。

以上是通俗说明，法律上以 LICENSE 全文为准。
