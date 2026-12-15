# CardStudio · 角色卡打包工具

> 把一个素材文件夹（Live2D 模型、VITS 语音包、人格文本、台词表）打成一个 `.lcard`，
> 让 LiveTTS 在手机上一键导入。纯本地处理，不联网；目标机器不需要装 Python。

## 下载

去 [Releases](../../releases) 拿最新的 `CardStudio-2.3.0-win64.zip`，解压后双击 `CardStudio.exe`。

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

打开后点「开始打包」，会弹出一个五步向导，一步一步走完就出卡：

```
① 上传外观   选 Live2D 模型文件夹（含 .model3.json）
② 上传语音   选语音包文件夹（含 meta.json 和两个 .ms）
③ 卡片信息   填 ID、名字，选画面取景
④ 检查素材   自动校验，红色错误清零才能继续
⑤ 打包完成   选输出位置，生成 .lcard
```

顶部常驻一条步骤条，能看见自己在第几步、每一步要做什么。已完成的步骤可以点回去改，
状态在步骤之间不会丢。中途可以取消，取消不会留下半截文件。

几处细节：

- **ID 是唯一必须合法的字段**。它会变成手机上存放这张卡的目录名，只能用小写字母、
  数字、下划线和短横线，最长 32 个字符。填错时输入框变红并写明原因，过不了第 3 步。
- **名字可以留空**，留空就用素材目录名。
- 第 1 步选到整个素材根目录（里面已经有 `vits/`）时，第 2 步会自动满足，也可以手动改选。
- 找 `model3.json` 时如果发现多个，会让你选，不会替你挑。

不想要向导也行，命令行一样能打（见下面「命令行」）。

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

## v3 卡与 3D 外观（2.0.0 新增）

2.0.0 起也能打 **v3 卡**：外观不再内嵌 Live2D，而是 `contents.anim`（支持 `pmx` / `gltf` / `image`）。
Live2D 模型由用户自己在 App 里导入，卡片用 `live2dHint` 指向它。

```powershell
# 打一张 v3 卡（PMX）
python cli.py pack 素材目录 -o 出卡.lcard --format 3 --pmx pmx\model.pmx --id mycard --name 我的卡

# 把卡片和用户的 Live2D 模型库做匹配，写出 bindings.json
python cli.py match-live2d --card 出卡.lcard --models Live2D库目录 --out bindings.json
```

v3 卡里会多出几个文件：`rig.json`（语义骨映射）、`expressions.json`（语义表情组）、
`materials.json`（材质/透明度/默认隐藏）、`idle.json`（烘焙待机）和 `report.json`（打包自证）。
**PMX 的贴图文件名允许中文**（v2 的 Live2D 卡仍要求 ASCII）。

**界面的向导也已经接上 v3**：第 1 步选外观类型（Live2D 模型 / 3D 模型（PMX / glTF）/ 只有语音），
第 4 步有一个可选的「绑定 Live2D 模型」折叠区（选模型库 → 自动匹配 → 写入 `bindings.json`）。
不选 3D 或只有语音就走旧的 v2（Live2D 内嵌）路径，行为不变。

## 界面（v2.3）

向导界面做了一轮简化与美化：顶部一条窄步骤条（数字 + 短标签），每页只留「第 X 步 · 共 5 步」+ 标题 + 一句说明；
控件收进圆角卡片；主按钮唯一且醒目，次要操作变成链接式文字；第 4 步先给结论卡（错误/警告/提示靠右），再列问题与提示。

## 角色语言校验（v2.2）

语音、人设、台词的**语言对不上**会在打包时拦住，不到手机上才发现。

- `vits/meta.json` 的符号表判语言（权威）：带声调数字的拼音音素 → `zh`；日文 Open JTalk 音素（`ʃ ʧ ʦ ɯ ɹ ə ɥ ⁼ ʰ` 等）→ `ja`；其余 → `other`
- `persona.txt` / `lines.json` 的文本也判一次（假名多 → ja；几乎无假名且汉字多 → zh）
- 一致才出卡；不一致报 `E8101`（文案带 `voice=ja persona=zh` 这种详情）
- 显式 `manifest.language` 与语音冲突 → `E8103`；值非法 → `E8104`；语音判定不出 → `W8102`（按 other 放行）
- v3 卡会写：`manifest.language`（顶层）与 `report.json.language = {voice, persona, lines, consistent}`
- 向导第 4 步会显示一行 `语言：…`（不一致时变红）

## 命令行

不想开界面时也能用（需要本机有 Python）:

```powershell
python cli.py validate 某张卡.lcard          # 只校验，加 --json 拿结构化结果
python cli.py pack 素材目录 -o 输出.lcard --id mycard --name 我的角色
python cli.py unpack 某张卡.lcard -d 解包目录
python cli.py inspect 某张卡.lcard           # 只体检，不落盘
```

退出码：`0` 通过、`1` 有错误、`2` 参数错、`3` 读写失败。

## 语音包从哪来（转换器）

社区里的 VITS 模型基本都是 PyTorch 的 `.pth`，而卡里要用的是 MindSpore Lite 的 `.ms`。
中间需要转换一次。仓库里 `converter/` 就是干这件事的：

```powershell
python converter\build_voice_pack.py --model HK416 -o E:\out\hk416
python converter\build_voice_pack.py --pth G_latest.pth --config finetune_speaker.json -o E:\out\x
```

输出是 `<输出目录>\vits\`，直接拿去当向导第 2 步的语音包：

```
vits/
├── meta.json      描述文件（采样率、符号表、两个模型的位置）
├── text2dur.ms    文字 → 时长
├── mel2wav.ms     声学特征 → 波形
└── tts/           日语前端数据（声调词典、假名音素表）
```

一个 151 MB 的模型跑完大约 37 秒，产出 121 MB。转好的 `.ms` 会留在中间目录里，
再跑一次只花十秒左右（跳过已完成的部分）。

转换依赖两样东西，需要在 `converter/config.json` 里配好路径：

- **MindSpore Lite 工具链**（`converter_lite.exe` 与 `benchmark.exe`），官方包自带，不随本仓库分发
- **Python 环境**（需要 torch / onnx / onnxruntime）

两个前提限制得说在前面：

- **只支持经典 VITS**（22.05 kHz，MoeGoe 那一系）。GPT-SoVITS、RVC 都是不同架构，转不了
- 转换过程会做算子审计，遇到 MindSpore Lite 跑不了的算子会直接失败。
  这是刻意的 —— 硬转过去的结果是端上拿到全零输出且**不报错**，比转换失败难查得多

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
- **语音模型不会被真正验证**。程序只检查 `text2dur.ms` / `mel2wav.ms` 是否存在、是不是 0 字节，不会去解析 MindSpore Lite 格式。换句话说，把一个无关文件改名成 `.ms` 也能打包成功，要到手机上才会暴露。所以语音包请务必用 `converter/` 转出来，别手改名。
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
