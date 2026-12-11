# VITS → LiveTTS 语音包 一键转换

把**经典 VITS 模型**（`G_*.pth` + `config.json`）转换成 LiveTTS 角色卡能直接用的语音包：
两段 MindSpore Lite 模型 + `meta.json` + 端侧 G2P 数据。

脚本不是从零写的，而是把 `E:\liveTTS\vits\scripts\` 里已经跑通的样板
（`export_onnx_v2.py` / `export_dp_mobile.py` / `make_meta.py` /
`export_accent_dict.py` / `extract_kana_phoneme.py` / `rewrite_onnx.py`）
参数化后合进一个入口，样板里的四个坑位做法原样保留。

---

## 1. 快速开始

```powershell
$py = 'D:\VITS更新计划\4_训练工具\vits-upgrade\.venv\Scripts\python.exe'

# A. registry 里已登记的模型（推荐）
& $py E:\liveTTS\converter\build_voice_pack.py --model HK416 -o E:\out\hk416_voice

# B. 外部模型，直接给路径
& $py E:\liveTTS\converter\build_voice_pack.py `
    --pth  E:\some\where\G_latest.pth `
    --config E:\some\where\finetune_speaker.json `
    --name MY_VOICE -o E:\out\my_voice
```

产物直接就是**角色卡素材目录**，可以交给 CardStudio：

```powershell
& $py E:\liveTTS\cardstudio\cli.py validate E:\out\hk416_voice --mode dir
& $py E:\liveTTS\cardstudio\cli.py pack     E:\out\hk416_voice -o hk416.lcard --id hk416 --name HK416
```

验证一个 151.5 MiB（158.9 MB）的模型（HK416）全流程 **36.6 秒**，产物 5 个文件与线上在用的
`vits/ms_v2/*.ms`、`_cards/hk416/vits/*` **SHA256 逐字节一致**。

---

## 2. 产物结构

```
<输出目录>/
├── vits/
│   ├── meta.json          # 推理器唯一入口（字段见下）
│   ├── text2dur.ms        # 28,114,480 B   (x, x_lengths, sid) -> (m_p, logs_p, x_mask, logw)
│   ├── mel2wav.ms         # 92,784,488 B   (z_p, y_mask, sid)   -> audio
│   └── tts/
│       ├── accent_dict.json   # 词 -> 带声调音素串（日语音素表）
│       └── kana_phoneme.json  # 假名 -> 音素映射
```

**为什么是 `<输出>/vits/` 而不是直接平铺在输出目录**（这是一个任务书没提到、
但会直接导致验收失败的坑）：

* 运行时布局规定语音目录固定叫 `vits`（`cardstudio/core/constants.py: VOICE_DIR_DEFAULT`），
  `manifest.build_manifest()` 只会去扫 `<素材目录>/vits/meta.json`，
  扫不到就报 `E3006 contents 缺 voice`；
* 所以 `validate --mode dir` 要求输出目录里必须存在 `vits/` 这一层。
  平铺布局过不了校验（实测：`错误 1 / E3001 contents 不含任何已知块 / 可导入=否`）。
* 只想拿纯语音包（自己塞进别的卡）时用 `--layout flat`，此时脚本会明确提示
  这种布局不能过 CardStudio 的目录校验。

`meta.json` 字段（照抄 `make_meta.py`，注意 ArkTS 不做嵌套对象解析，`speakers` 用数组）：

```json
{
 "engine": "vits-mobile/v1",
 "name": "HK416",
 "sample_rate": 22050,
 "hop_length": 256,
 "add_blank": true,
 "n_speakers": 3,
 "speakers": [{"name": "HK416", "id": 0}, {"name": "specialweek", "id": 1}, {"name": "zhongli", "id": 2}],
 "symbols": ["_", ",", ".", "..."],
 "g2p_type": "ja-kana-dict",
 "accent_dict": "tts/accent_dict.json",
 "kana_table": "tts/kana_phoneme.json",
 "model_text2dur": "text2dur.ms",
 "model_mel2wav": "mel2wav.ms",
 "duration_mode": "builtin"
}
```

所有 `*.json` / `.ms` 里的路径都**相对 `meta.json` 所在目录**，整目录搬走即可用。

---

## 3. 流程与实测耗时

| # | 步骤 | 做什么 | 实测（HK416 158.9 MB） |
|---|---|---|---|
| 1 | 解析输入 | registry 取 `config`/`checkpoint`，或直接 `--pth/--config` | 0.0 s |
| 2 | 加载模型 | torch 加载权重，**先**把 `vits.modules` 的 spline 换成 `transforms_mobile` 版 | 6.4 s |
| 3 | 导出 ONNX | 两段：`text2dur` + `mel2wav`（opset 17，动态 T 轴） | 4.8 s |
| 4 | 算子审计 | 统计算子 + 危险算子检查 + `Pow(x,2)→Mul` 图改写 | 0.3 s |
| 5 | 数值对比 | ONNX Runtime 与 torch 前向逐张量 rel_err、音频 SNR | 2.4 s |
| 6 | 确认工具链 | `converter_lite.exe` / `benchmark.exe` / dll 目录是否都在 | 0.0 s |
| 7 | 转 `.ms` | converter_lite 两次（text2dur 15.6 s + mel2wav 6.2 s） | 21.8 s |
| 8 | benchmark | 两个 `.ms` 各跑一次加载验证 | 0.4 s |
| 9 | 写 meta | 按上面字段写 `vits/meta.json` | 0.0 s |
| 10 | 生成 tts/ | 198 条声调词表 + 111 条假名表 | 0.1 s |
| 11 | CardStudio 校验 | `validate <out> --mode dir` | 0.1 s |
| | **合计** | | **36.6 s** |

断点续跑实测：ONNX 与 `.ms` 都在时重跑全程 **7.1 s**（打印「复用已有 ONNX」/
「已存在，跳过转换」），只有 `--force` 才会重导重转。

体积：整包 **120.9 MB**（两个 `.ms` 占 120.9 MB，其余 json 共 24 KB）。

> 备注：任务书里写的「两个 `.ms` 各 88.5 MB」不准，实际 `text2dur.ms` 是
> **28.1 MB**、`mel2wav.ms` 是 **92.8 MB**（以 `vits/ms_v2/` 里的真值为准）。

---

## 4. 命令行参数

```
输入（二选一）
  --model NAME          registry.json 里的模型名（推荐）
  --pth PATH            checkpoint（.pth）
  --config PATH         config（finetune_speaker.json 等）
  --name NAME           角色名，写进 meta.json；缺省用 registry 名 / pth 文件名
  --registry PATH       registry.json 路径

输出
  -o/--output DIR       输出目录（必填）
  --layout card|flat    card=<out>/vits/（默认，能过 CardStudio 校验）；flat=直接放 <out>/
  --work DIR            中间产物目录（默认本目录 _work/，放 ONNX 与 build_report.json）

环境
  --converter-root DIR  MindSpore Lite 根目录（含 tools/ 与 runtime/）
  --livetts-root DIR    liveTTS 根目录（用它的 vits/src）
  --python PATH         跑 CardStudio 用的解释器（默认当前解释器）
  --opset N             ONNX opset，默认 17

行为
  --text / --lang       导出时喂给 torch 的测试文本 / 语言（默认「指揮官、準備ができました。」/ auto）
  --speaker-sid N       导出用示例说话人 id（默认 0）
  --force               强制重导 ONNX + 重转 .ms
  --force-tts           强制重新生成 tts/ 数据
  --allow-risky-ops     审计命中危险算子也继续（产物大概率静音，仅供实验）
  --allow-mismatch      ONNX/torch 数值偏差 >1e-2 也继续（仅供实验）
  --no-benchmark / --no-validate      跳过对应步骤
  --converter-timeout S converter 单步超时，默认 1800
  --accent-dict / --kana-table PATH   直接用现成的前端数据
```

### 配置与环境变量

`config.json`（与本脚本同目录）存默认路径；**命令行 > 环境变量 > config.json > 内置默认值**。

| config.json 键 | 环境变量 | 说明 |
|---|---|---|
| `livetts_root` | `LIVETTS_ROOT` | liveTTS 根目录（读 `vits/src`、registry） |
| `converter_root` | `LIVETTS_MSLITE_ROOT` | MSLite 2.5 根目录 |
| `registry` | `LIVETTS_REGISTRY` | 模型登记表 |
| `work_dir` | `LIVETTS_CONVERTER_WORK` | 中间产物目录 |
| `cardstudio_cli` | `CARDSTUDIO_CLI` | 用来做最后一步校验 |
| `python` | `VITS_CONVERTER_PYTHON` | 跑校验的解释器 |
| `opset` / `test_text` / `lang` / `speaker_sid` / `converter_timeout` / `dangerous_ops` / `tts_fallback_dirs` | — | 调参用 |

工具链**不复制进本目录**（几百 MB），只存路径。换机器只要改 `config.json` 或
`$env:LIVETTS_MSLITE_ROOT`。

---

## 5. 坑位（a–d 是任务书里的，后面是实测中新踩的）

**a. converter_lite 的 DLL 路径。**
`converter_lite.exe` 依赖同目录 dll，子进程 `PATH` 必须前置
`tools/converter/converter` 和 `tools/converter/lib`；`benchmark.exe` 要
`runtime/lib` 和 `runtime/third_party/glog`。脚本用的是**最小环境**：

```python
env = {"SystemRoot": r"C:\Windows", "SystemDrive": "C:", "TEMP": ..., "TMP": ...,
       "PATH": f"{conv_dir};{conv_lib};C:\\Windows\\System32"}
```

不要直接继承 `os.environ`——系统 `PATH` 里的同名 dll 会抢先被加载，
出现「样板机器能跑、这台机器 `LoadLibrary` 失败」。

**b. 成败不看 exit code。**
`converter_lite` 明明失败也可能返回 0，成功时会打印 `CONVERT RESULT SUCCESS:0`。
脚本判定条件是：输出里出现 `SUCCESS` **且** 产物文件存在且 ≥1 MiB。
失败时把最后 25 行输出打出来，并给常见原因（不支持的算子 / opset 太新 / 文件被占用）。

**c. 动态 shape 的 benchmark 必然报错，不算失败。**
两个 `.ms` 的 benchmark 都会打印：

```
[ERROR] ... tensor_util.cc:181] CheckTensorsInvalid] The shape of tensor contains
negative dimension,check the model and assign the input shape with method Resize().
```

这是动态 T 轴的正常表现（端侧运行时才 `Resize()`）。脚本把它归类为
`dynamic-ok`，只在出现 `Not a MindSpore model` / `Load Model Failed` 这类
真失败标记时才认为转换失败。

**d. 危险算子必须提前规避，而且要审计。**
`NonZero / ScatterND / GatherND / GatherElements / CumSum / Loop / Scan`
在 MSLite 2.5 CPU 后端支持极差，converter 会把整条计算链优化掉，
端侧拿到**全零 buffer 且不报错**。做法两层：

1. 建模型**之前**把 `vits.modules.piecewise_rational_quadratic_transform`
   换成 `vits.transforms_mobile` 的实现（`where` 代替掩码赋值、`cat` 代替下标赋值、
   三角矩阵乘代替 `cumsum`、one-hot 求和代替 `gather`）；
2. 导出后逐图数算子，命中危险算子直接 **判失败**（除非 `--allow-risky-ops`）。

本次审计结果：

| 图 | 算子数 | 危险算子 |
|---|---|---|
| `text2dur.onnx` | 34 种 / 3975 个节点 | **无** ✓ |
| `mel2wav.onnx` | 19 种 / 1031 个节点 | **无** ✓ |

**e.（新）`Pow(x, 2)` 也要改写。**
它不在 danger list 里，但 MSLite 没有 `Pow` 的 CPU kernel（`PowFusion` 构建失败）。
`text2dur` 图里有 **9 处** `Pow(x,2)`，脚本自动改写成 `Mul(x,x)`
（照抄 `rewrite_onnx.py` 的规则，只处理指数恒为 2）。

**f.（新）必须用「两段」而不是「三段」ONNX。**
任务书让复用 `export_mobile_onnx.py` 的 A/B/C 三段，但验收要的是
`text2dur.ms` + `mel2wav.ms`。三段设计里 `xh` 是 `encp` 的孤立输出
（只输出、不参与后续计算），converter 会把它整个计算链优化掉 → 端侧 `dp` 全 0。
所以实际照 `export_onnx_v2.py` 的 v2 两段式：`text2dur` 内部就是
`enc_p + emb_g + dp`，`mel2wav` 内部自己算 `g = emb_g(sid)`，中间值全是内部变量。

**g.（新）控制台编码会炸。**
`meta.json` 的 `symbols` 里有 IPA 字符（`ʃ ʧ ʦ ɯ ɹ ə ɥ ⁼ ʰ` 以及 `↑↓→…`），
中文 Windows 控制台默认 cp936，`print` 它们直接 `UnicodeEncodeError`。
脚本开头把 `sys.stdout/stderr` `reconfigure(encoding="utf-8")`。

**h.（新）PowerShell 里别用 `2>&1`。**
torch 会把 `FutureWarning`/`TracerWarning` 写到 stderr，PowerShell 的
`2>&1` 会把它变成 `NativeCommandError`，导致 pwsh 返回 1（python 实际返回 0）。
验收时正常执行即可，要安静就 `2>$null` 或 `$ErrorActionPreference='Continue'`。

**i.（新）声调词典要按组去重。**
`export_accent_dict.py` 用 `dict[group][word]` 存，天然去重；直接 append 会多出
2 条重复词（`とても`/`少し`），产物变成 200 条 13,857 B，与线上 198 条 13,713 B 不一致。

**j.（新）pyopenjtalk 的 stderr 噪音无害。**
生成 `kana_phoneme.json` 时会出现
`JPCommonLabel_push_word() ... First mora should not be long vowel symbol` /
`No phoneme`（来自单字「ー」）。不影响映射表产出。

---

## 6. 和 CardStudio 的关系

```
build_voice_pack.py  →  <out>/vits/{meta.json,*.ms,tts/}   ← 卡素材目录（本工具产出）
                              ↓
cardstudio/cli.py validate <out> --mode dir                → 错误数 / 可导入
                              ↓
cardstudio/cli.py pack     <out> -o xxx.lcard --id --name  → .lcard（可导入 App）
```

* 本工具**只负责产出语音包**，不产 `live2d/`、`persona.txt`、`lines.json`。
  所以校验会剩 1 个 warning（W3001 没外观）和 4 个 info——都允许，**错误 0 即通过**。
* CardStudio 的语音相关硬性要求（全部已满足）：
  * `vits/{text2dur.ms, mel2wav.ms, meta.json}` 三件套存在（E3009）
  * `meta.json` 有 `sample_rate`(正整数) / `symbols`(非空数组) /
    `model_text2dur` / `model_mel2wav`（E3011、E5002、E5003、E5004）
  * `accent_dict` / `kana_table` 指向的文件真实存在（W3007）
  * `symbols[0] == "_"`（W3008）、`speakers` 非空（W3009）
  * `sample_rate` 在白名单 `22050/24000/44100/48000` 内（W5001），22050 是唯一真机实测值（I5002）
* 本工具最后一步会自己调一次 `cli.py validate`，把结果并进耗时表和
  `_work/<NAME>/build_report.json`。校验不通过时脚本退出码为 1。

实测输出（HK416）：

```
校验：E:\liveTTS\converter\_out\hk416
  结果：通过
  可解析：是    可导入：是
  问题：错误 0 / 警告 1 / 提示 4
  [warning] W3001 manifest.json  这张卡没有自带外观，导入后会沿用宿主/内置外观
  [info] I5001 vits  语音模型只校验存在性/大小，未校验是否为有效 MS Lite 模型
  [info] I5002 vits/meta.json  当前采样率为 22050；22050 是当前唯一真机实测的采样率
  ...
```

---

## 7. `tts/` 前端数据：哪些能自动生成、哪些要手工

| 文件 | 内容 | 能否自动生成 |
|---|---|---|
| `tts/kana_phoneme.json` | 假名 → 音素（111 条） | 能，前提是 venv 里装了 `pyopenjtalk`；它给的是**日语**读音表，与具体模型权重无关 |
| `tts/accent_dict.json` | 词 → 带声调音素串（198 条） | 能，需要 `vits/src/text/japanese.py`（内部同样走 pyopenjtalk）；词表是通用日语常用词 + 军事/角色台词词 |

兜底顺序（脚本内已实现）：

1. `--accent-dict` / `--kana-table` 显式给文件；
2. 现场生成（推荐，当前环境 `pyopenjtalk` 可用，产物与 `vits/onnx/hk416_mobile/` 里的逐字节一致）；
3. 生成失败 → 去 `config.json` 的 `tts_fallback_dirs`（默认 `vits/onnx/hk416_mobile`）
   找同名现成文件复用，并打印用了哪一个；
4. 三条路都不通 → 明确报错，告诉你缺什么、怎么补。

**需要手工准备的模型类型**：

* **非日语模型**（纯中文 `mandarin_cleaners`、纯英文 `cjke_cleaners2` 等）：
  端侧目前只有一套 G2P（`meta.json` 的 `g2p_type` 固定为 `ja-kana-dict`），
  假名表/声调表对它们没有意义。这类模型需要先给端侧加一个对应语言的 `g2p_type`，
  属于端侧功能开发，不是本转换器能解决的；
* 需要在词表里增加**特定角色的台词词**（避免规则拼错声调）：改本脚本的
  `ACCENT_KANJI` / `ACCENT_KANA` 再 `--force-tts`，或者直接替换 `tts/*.json`。

---

## 8. 断点续跑与清理

| 文件 | 位置 | 复用规则 |
|---|---|---|
| `*.text2dur.onnx` / `*.mel2wav.onnx` | `_work/<NAME>/onnx/` | 存在且 >1 MiB 就复用（`--force` 重导） |
| `text2dur.ms` / `mel2wav.ms` | `<out>/vits/` | 存在且 >1 MiB 就跳过转换（`--force` 重转） |
| `tts/*.json` | `<out>/vits/tts/` | 存在就跳过（`--force-tts` 重生成） |
| `build_report.json` | `_work/<NAME>/` | 每次覆盖，含算子统计、rel_err、逐步耗时、大小 |

* 中间产物（ONNX 共约 121 MB / 次）在 `_work/` 下，随时可整个删掉，不影响已产出的 `.ms`。
* `--force` **只**覆盖工具自己输出目录里的那两个 `.ms`；
  不会碰 `E:\liveTTS\vits\`、`vits/ms_v2/`、`_cards/` 下任何既有 `.ms`。
* 输入侧全只读：脚本只 `import` `vits/src` 的模块、读 `registry.json` 和 `.pth`，
  不写 `E:\liveTTS\converter\` 以外的任何位置。

---

## 9. 文件清单

```
E:\liveTTS\converter\
├── build_voice_pack.py   主入口（1275 行，含完整流程 + 校验 + 报告）
├── config.json           工具链路径与默认参数（支持环境变量覆盖）
├── README.md             本文
├── _work\                中间产物（ONNX / build_report.json），可删
└── _out\hk416\           实测产出示例（vits/ 下 5 个文件，120.9 MB）
```

### 换一个模型要改什么

* registry 里登记过的：只改 `--model`；
* 外部的：`--pth --config [--name]`，其余全自动（符号表长度按**权重**反推，
  config 里 `symbols` 与权重不匹配时会自动改用内置规范表并打警告）；
* 采样率不是 22050 的（24000/44100/48000）也能转，但端侧只有 22050 真机实测，
  会收到 W5001/I5002 提示。
