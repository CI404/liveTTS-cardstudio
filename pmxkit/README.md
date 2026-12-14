# pmxkit —— PMX 分析 / 烘焙包（纯标准库 Python）

把 PMX 2.0/2.1 模型分析成手机端引擎要的四个烘焙 JSON（`rig` / `expressions` / `materials` / `idle`）
以及报告用的 `counts` / `textures` / `warnings` / `errors`。**不依赖 Node、PIL、numpy**，
运行时不再读取任何 JS 文件（语义表已生成进包内）。

> 契约来源：`E:\liveTTS\docs\PACKER_HANDOFF.md` §3–§7、§9、§11；
> 接口约定：`E:\liveTTS\docs\PACKER_ALIGN_v3.md` §3（工作包 A pmxkit）。

## 文件

| 文件 | 作用 |
|---|---|
| `__init__.py` | 对外入口 `analyze()`、`list_textures()`、`texture_files()` |
| `pmx.py` | PMX 2.0/2.1 二进制解析（纯标准库）；`PmxError` |
| `semantic.py` | 语义骨映射（从 `mmd-standard.js` v1.0.0 移植：别名形态 / 模糊 / 几何补侧别 / 结构回退） |
| `semantic_data.py` | **生成物**：72 条语义 / 122 个目标的数据表（运行时只用它枚举） |
| `morph.py` | 语义表情组（从 `mmd-expression.js` 移植：21 组 → 规格 9 组） |
| `morph_data.py` | **生成物**：21 个表情组的别名/子串/面板数据表 |
| `textures.py` | 贴图存在性 / 尺寸（文件头）/ `bytesDecoded` / oversize / TGA→PNG 可选工具 |
| `bake.py` | 组装 `rig` / `expressions` / `materials` / `idle` |
| `tools/extract_js_tables.py` | 开发期工具：从自研引擎 JS 重新生成上面两个数据文件（运行时不调用） |

测试：`tests/test_pmxkit_unit.py`（合成 PMX + 解析/语义/表情/贴图/fuzz 边界）、
`tests/test_pmxkit_real.py`（三张目标模型 + `F:\MMD\模型\人物` 全部 24 个 PMX）。

## 对外接口

```python
import pmxkit
result = pmxkit.analyze(pmx_path)      # str 或 pathlib.Path
```

返回契约字段（`PACKER_ALIGN_v3.md` §3）：

```python
{
  "counts":  {"vertices": int, "triangles": int, "materials": int, "bones": int,
              "morphs": int, "rigidBodies": int, "joints": int},
  "textures": {"used": int, "loaded": int, "missing": [str], "converted": int,
               "bytesBefore": int, "bytesAfter": int, "bytesDecoded": int,
               "oversize": [{"path": str, "w": int, "h": int}]},
  "rig":         dict,   # §3
  "expressions": dict,   # §4
  "materials":   dict,   # §5
  "idle":        dict,   # §6
  "warnings":    [str],
  "errors":      [str],
}
```

**额外附带的键**（只增不改；与 core-v3 对齐过）：

| 键 | 类型 | 含义 |
|---|---|---|
| `texturePaths` | `[str]` | 被**材质主贴图**引用的 PMX 原始引用串（去重、按材质顺序、原样含 `\`）。打包器复制贴图的清单；`len == textures.used` |
| `textureResolved` | `{raw: abs_path}` | 已找到贴图的真实磁盘路径（大小写不敏感兜底后的结果）；缺失的不在表里 |
| `sdef` | `bool` | 是否存在 SDEF 权重顶点（规格 §9 建议在 report 标 `sdef:true`） |

便捷函数（各解析一次）：

```python
pmxkit.list_textures(pmx_path)   # -> [str]  同 texturePaths
pmxkit.texture_files(pmx_path)   # -> {raw_ref: abs_disk_path}（只含找到的）
```

**异常**：读文件失败、损坏/截断、非 PMX、版本不支持、索引越界等一律抛
`pmxkit.PmxError`（也是 `pmxkit.pmx.PmxError`，带 `offset` / `section` 属性）。
`analyze()` 不吞异常；core 侧已在 `report.json.errors` 里降级记录。

## 四件烘焙产物

### rig（PACKER_HANDOFF §3）

- `bones`：**全部 122 个带侧别语义目标**（`ALL_SEMANTIC_IDS`，顺序同 `mmd-standard.js`）→ 骨骼下标；
  未解析或 `confidence=low` 写 `-1`。
- `confidence`：只列已解析的语义（`high`/`medium`/`low`）；**`low` 也保留**，但同时：
  `bones` 写 `-1`、`unresolved` 收录、`warnings` 记一条 `[rig] 低置信度骨映射 …`（运行时不用）。
- `unresolved`：`bones` 为 -1 的语义（按字典顺序），即「未解析 + low」。
- `modelHeight`：绑定姿势下**被面引用顶点**的包围盒高度（MMD 单位，与 `mmd-standard.js`
  `getStandardInfo().height` 同口径）；没有网格时退回骨骼包围盒，再不行退回 20；保留 4 位小数。
  与 JS 版逐模型对拍一致（HK416 = 21.2088、Clukay = 10.0601、Noelle = 18.7938）。
- `normalizedAmplitudes`：`{"breath": 0.0020, "sway": 0.0035, "headBob": 0.0010}`，是**高度比例**。
  这是规格 §6 示例值的**模型无关默认值**（不是逐模型测出来的；对应引擎 `STANDARD_MOTION_DEFAULTS`
  的 0.20% / 0.35% / 0.10%）。引擎按 `modelHeight × 比例` 换算。

语义解析优先级（与引擎一致，`via` 记录命中档）：
`canonical → variant → alias → enfield → fuzzy → structure`（另有 `geometry-side` 补侧别）。
`semantic.resolve_all(model)` 的 `map` 每条含
`{id, base_id, side, index, name, name_en, confidence, tier, via, rule}`；
`semantic.get_standard_info(model)` 给出 `height`、`key_bones`、`coverage`。

置信度分档：`high ≥ 0.85` / `medium ≥ 0.60` / `low < 0.60`（与 `confidenceTier` 一致）。

### expressions（PACKER_HANDOFF §4）

- `groups`：**只有规格的 9 个组**，键顺序固定：
  `blink / mouth / blush / smile / angry / sad / tear / sweat / shadow` → morph 下标数组。
  由引擎 21 个语义组折叠而来（与引擎 `hasBlink` / `hasMouth` 口径一致）：
  - `blink` ← `blink + blink.L + blink.R + wink + wink.L + wink.R`
  - `mouth` ← `mouth + mouth.a/i/u/e/o/n`
  - 其余一一对应；`surprise` / `eyeOther` 不输出（规格 9 组之外）。
  组内按命中分数降序（同分保持子组顺序与 morph 顺序）；同一下标不会重复。
- `types`：`{下标字符串: PMX morph 类型小写}`，覆盖 groups 里出现的每个下标；
  类型取 PMX 定义（`group/vertex/bone/uv/uv1..uv4/material/flip/impulse`）。
- `confidence`：每个有命中的组取**最高分命中的档位**（`high`/`medium`/`low`）；
  空组不写。别名整名命中通常 `high`；面板/材质启发式多为 `medium`（如 HK416 的 blush=0.80 → medium）。
- `unresolved`：空组的名字（按 9 组顺序）。

分类规则完全沿用 `mmd-expression.js`：整名别名（日文 1.0 / 罗马字 0.9 / 英文 0.88 / 中文 0.86）→
组 morph 递归继承（×0.95，带自引用环保护）→ 面板/类型/token 启发式 → 面板 mouth 的元音正则。
`inverse`（消/off/隠…）在内部 detail 里记录，不进入 9 组输出。

### materials（PACKER_HANDOFF §5）

`items` 每个材质：

```jsonc
{ "index": 0, "name": "MatA", "alpha": 1.0, "transparent": false,
  "hiddenByDefault": false, "depthHint": "opaque" }
```

- `alpha` = `clamp01(diffuse.a)`（6 位小数）。
- `alpha <= 0.004` → `hiddenByDefault: true` + `reason: "alpha<=0.004"`；此时 `transparent=false`、
  `depthHint="opaque"`（与规格示例的「影」材质一致）。
- `transparent` = 未隐藏 且（`alpha < 1` 或材质 flags 带透明标记）。PMX 2.0 规范**没有**标准透明位，
  这里把保留位 `0x20` 视为透明标记（实测 24 个夹具没有模型用到该位）。
- `depthHint` = `transparent ? "transparent" : "opaque"`（每个 item 都有）。
- `fallbackColor`：材质主贴图**缺失**或**无法解码**（DDS / TGA / 未知格式）时给 `[r, g, b]`
  （材质 diffuse RGB，0..1，6 位小数）；正常贴图不写该键。
- `hidePatterns`：默认候选 `["影", "輪郭", "shadow", "outline"]` 里**真正命中**材质名/通用名的子串
  （匹配口径同引擎：NFKC + 小写 + 去分隔符后 `includes`）；`matchedHidden` = 命中的不同材质数。
  三张目标模型实测：HK416 → `["shadow"]` / 2（`Hair_Shadow_mtr`、`Eye_Shadow_mtr`）；
  Clukay / Noelle → `[]` / 0。需要自定义时调用 `bake.bake_materials(..., hide_patterns=...)`
  或让 core 覆盖 `manifest.hide`（`analyze` 输出与 manifest 解耦）。
- 半透明（`transparent` 且 `alpha < 0.999`）材质会在 `warnings` 记一条（如 `Hair_Shadow_mtr alpha=0.4`）。

### idle（PACKER_HANDOFF §6）

```jsonc
{ "version": 1, "fps": 30, "loop": true, "durationSec": 4.0,
  "firstFrameClosesLoop": true, "boneTracks": [...], "morphTracks": [...] }
```

- 30 fps、4 s（121 个关键帧，t=0…4.0）；所有轨道是 `sin(2πt/4)` / `sin(4πt/4)` 的周期函数，
  首尾值四舍五入后严格相等（实测首尾差 0）。
- `boneTracks`（6 条，语义骨名 + 通道）：
  - `center` translation：x = `sway×modelHeight×sin`，y = `breath×modelHeight×sin`；
    rotation：绕 Z 轴 0.9°（`STANDARD_MOTION_DEFAULTS.sway.centerRollDeg`）。
  - `upperBody` translation：y = `breath×modelHeight×sin`；
    rotation：绕 X 轴 0.6°（`breathing.chestPitchDeg`）。
  - `head` translation：y = `headBob×modelHeight×sin`；
    rotation：yaw 2.0° / pitch 1.5°（二倍频）/ roll 1.0°（绕 Y/X/Z 合成，四元数 xyzw 归一化）。
  - 旋转振幅是**固定角度（度，与模型高度无关）**，不是模型测量值。
- `morphTracks`：一条 `blink`，关键帧 `[0,0] [1.2,0] [1.26,1] [1.38,0] [4.0,0]`。
- 首尾闭合检查：所有轨道首/末关键帧各分量（不含时间）最大差 `< 1e-3` 才置 `loop=true` /
  `firstFrameClosesLoop=true`；否则两者 `false` 并在 `warnings` 写 `[idle] …`。
- 关键帧值 / 时间保留 6 位小数；四元数按归一化后四舍五入（误差 < 1e-5）。

## 贴图统计口径（PACKER_HANDOFF §11）

- `used` = 材质**主贴图**（`material.texture_index`）实际引用、按 PMX 原始引用串去重的数量
  （与引擎 `texturesUsed` 口径一致；sphere / toon 贴图不计入）。
- `loaded` = 上述引用中在磁盘找到文件的个数；`missing` = 找不到的 **PMX 原始引用串**列表。
  找不到文件时写 `errors` 一条（含材质名），对应材质在 `materials.items` 里得到 `fallbackColor`。
- 路径解析：`\` 视同 `/`；**逐级大小写不敏感兜底**（HK416 的 `sourceimages\pupil_hk416.png` →
  磁盘 `Pupil_HK416.png`，10 张大小写不一致会汇总成一条 warning）。写卡时条目名应使用
  `texturePaths` 的原始串（逐字节一致），源文件用 `textureResolved` 的路径。
- 尺寸只读文件头：PNG（IHDR）/ JPEG（SOF 标记）/ BMP（DIB）/ TGA（18 字节头）；按**魔数**识别，
  所以 `.spa/.sph` 里其实是 PNG/BMP 的也能读；**DDS 不解析**（`bytesDecoded` 不计它，见偏差）。
- `bytesBefore = Σ 磁盘文件大小`（同一实际文件只算一次）；`bytesAfter = bytesBefore`；
  `converted = 0`（`analyze` 不写文件，不做自动转换）。
- `bytesDecoded = Σ(w*h*4)`（只算拿到尺寸的贴图）；`> 128 MB` 时写 warning。
- `oversize`：最长边 `> 2048` 的贴图列表（按首次引用顺序；`path` 是 PMX 原始引用串）。
- 额外 warning：TGA 未转换、DDS 不解析、未知格式、索引越界、大小写不一致、解码总量超预算。

### TGA→PNG（可选工具，`analyze` 不自动调用）

`textures.tga_to_png_bytes(data)` / `textures.convert_tga_to_png(src, dst)` 是纯标准库实现
（zlib + struct 手写 PNG，支持 1/2/3 与 RLE 9/10/11、8/24/32 位）。适合打包/交付阶段把卡里的 TGA
先转成 PNG 再入卡（`analyze` 本身不写文件，因此 `converted` 恒 0、TGA 只记 warning）。

## counts 口径

- `vertices` / `triangles`（面索引数 / 3）/ `materials` / `bones` / `morphs`：解析出的数量。
- `rigidBodies` / `joints`：PMX 头里的声明数量；PMX 2.1 关节类型非 0（布局未定义）时停止解析尾部，
  但计数仍按声明值。PMX 2.1 的软体只读数量并跳过（不解析数据）。

## 已知偏差 / 限制

1. **DDS 不解析**（对齐决策 D6）：不解码、不读尺寸，`bytesDecoded` 不含 DDS；材质 `fallbackColor` +
   warning。`bytesBefore` 仍统计其磁盘大小。
2. **TGA 不自动转换**：`analyze` 只读文件头计尺寸并给 warning + `fallbackColor`；
   `converted` 恒 0、`bytesAfter == bytesBefore`。需要时用上文的 TGA→PNG 工具。
3. **顶点 > 65,535 不拆 mesh**（D7）：只写 warning（`counts.vertices` 已含该数），由运行时/适配器处理。
4. **SDEF 只标记**：权重原样保留（`VertexBlock.sdef`），`analyze` 额外返回 `sdef: bool` + warning；
   不转换权重。
5. **PMX 2.1**：支持 morph 类型 9/10（flip/impulse）；软体（soft body）只读数量并跳过；
   关节类型 1+ 不猜布局（告警并停止尾部解析）。
6. **网格高度口径**：`modelHeight` 只统计被面引用的顶点（与引擎一致，排除废弃顶点）。
7. **贴图 `used` 只算主贴图**：sphere/toon 贴图不参与统计与 `texturePaths`；需要全量引用请由 core 侧
   （`core/pmxlayout.py`）或 `parse_pmx().textures` 获取。
8. **`rig.confidence` 含 `low`**（同时 `bones=-1`、进 `unresolved`）；`expressions.confidence` 只给有命中的组。
9. **语义表是 2026-12-12 版 `mmd-standard.js` v1.0.0 的快照**；引擎字典升级后需重跑
   `python pmxkit/tools/extract_js_tables.py --engine E:\自研引擎` 并重生成两个数据文件。
10. **坏文件**：24 个夹具里 `EL-Pr213-BosaHair\ボサ髪.pmx` 与
    `【HT】克劳迪娅\克劳迪娅\克劳迪娅.pmx` 结构损坏（引擎 JS 同样解析失败）；`analyze` 抛 `PmxError`。
11. **`error` 列表目前只来自贴图**（缺图/读不了）；解析错误以异常抛出，由调用方写入 report。

## 与引擎 JS 的对拍（2026-12-14）

- 语义：24 个夹具中可解析的 22 个，`resolve_all` 的 `map`（index / via / confidence / tier / rule）、
  `unresolved`、`stats`、`getStandardInfo().height` 与 `mmd-standard.js` **逐项一致**。
- 表情：21 个语义组的 `semantic` 与 `detail`（index / score / via / type / inverse）与
  `mmd-expression.js` **逐项一致**。
- 计数：三张目标模型与旧引擎/规格示例一致
  （HK416 53505/62131/77/292/235/150/132；Clukay 11422/13416/47/472/53/346/596；
  Noelle 19040/22778/28/329/49/235/357）。
- 批量覆盖（`F:\MMD\模型\人物`，24 个 PMX）：22 解析成功、2 结构损坏（如上）；角色模型（≥20 骨）19 个：
  **关键骨 6 个语义 114/114 = 100%**（展开 11 个语义 209/209 = 100%）、**blink 19/19、mouth 19/19、
  blush 15/19**（缺 blush：`Clukay`、`可露凱`、`ちびW`、`砂糖`）。

## 测试

```powershell
cd E:\liveTTS\cardstudio
$py='D:\VITS更新计划\4_训练工具\vits-upgrade\.venv\Scripts\python.exe'
& $py -m unittest discover -s tests -p "test_pmxkit*.py" -v
```

- 单元测试（合成 PMX）：不同索引宽度/编码、BDEF1/2/4/SDEF/QDEF、附加 UV、IK/付与/轴、
  display frame/刚体/关节、PMX 2.1 soft body 与 flip/impulse、缺失/损坏/截断与 fuzz（300 例随机变异，
  只允许 `PmxError` 或成功）、语义字典/模糊/结构回退、表情分类、贴图头、TGA→PNG、烘焙规则。
- 真实模型测试：三张目标模型的全量断言（counts/关键骨/表情组/贴图/材质/idle/告警）+
  24 个模型批量覆盖率。夹具不存在时整类 skip（不会修改 F: 盘）。
