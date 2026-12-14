# live2dkit —— 角色卡 ↔ 用户 Live2D 模型库的匹配与绑定

`PACKER_HANDOFF.md` §12（v3 卡：**Live2D 模型不随卡分发**，由打包器负责匹配）的打包器侧实现。
纯标准库（Python 3.8+；本机实测 3.12.10），零第三方依赖。

```
cardstudio/live2dkit/
├── __init__.py    暴露 scan_library / build_hint / match / read_bindings / write_bindings
├── scan.py        扫描模型库 → §12.3 models.json；build_hint → §12.2 live2dHint
├── match.py       §12.4 匹配算法（4 级证据 + 打分 + 置信度）
├── bindings.py    §12.5 live2d_bindings.json 读写与合并
└── README.md      本文件
```

> `bindings.py` 是在任务给定的 4 个文件之外多拆的一个模块（`read_bindings` / `write_bindings`
> 从 `__init__.py` 暴露），不改变对外接口。

---

## 1. 对外接口

`cardstudio` 根目录在 `sys.path` 上时直接 `import live2dkit`：

```python
live2dkit.scan_library(models_dir) -> dict            # §12.3 models.json 内容
live2dkit.build_hint(entry_or_model_dir) -> dict      # §12.2 live2dHint
live2dkit.match(card_id, card_manifest, models_index) -> {"matches": [...]}
live2dkit.read_bindings(path) -> dict                 # §12.5；不存在返回空骨架
live2dkit.write_bindings(path, bindings) -> None      # 合并写盘（保留用户手选）
```

辅助导出：`live2dkit.compute_param_sig(params)`、`live2dkit.canonical_params(params)`、
`live2dkit.normalize_name(text)`、`live2dkit.entry_stem(entry)`、`live2dkit.MATCH_THRESHOLD`。

### 1.1 `scan_library(models_dir)`

- 返回 `{"version": 1, "models": [entry, ...]}`（按 `modelId` 排序）。
- 只扫描目录，**不读 `.lcard` / zip**（v2 旧卡的迁移由 core-v3 负责）。
- 单个模型 `model3.json` 损坏/非对象 → 跳过该模型并记录到顶层 `"errors": [{modelId, dir, error}]`
  （**只在这种情况下才出现 `errors` 键**，正常输出严格是 `version` + `models`）。
- `models_dir` 不存在 → `FileNotFoundError`；不是目录 → `NotADirectoryError`。
- `models_dir` 本身就是一个模型目录时也能扫：`modelId` = 该目录名，`dir` = `"."`。

entry 字段（§12.3 + 两个可选扩展）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `modelId` | str | 模型 id（见 §1.4 扫描规则） |
| `name` | str | 展示名：`xklive.json` 的 `Name` > `model3.json` 的 `Name` > model3 文件名 stem |
| `dir` | str | 模型根目录，**相对 `models_dir`、正斜杠**（任务契约；§12.3 例子里的 `"live2d/hk416_full"` 是相对 `live2d/` 的父目录） |
| `entry` | str | model3 文件名（相对 `dir`），如 `hk416.model3.json` |
| `params` | list[str] | 排序去重后的参数 id 列表（来源见 §2）；拿不到是 `[]` |
| `motionGroups` | list[str] | `FileReferences.Motions` 的键（去空键），按名称排序 |
| `paramSig` | str \| null | `sha1:…`；`params` 为空时 `null`（见 §3） |
| `textures` | int | `FileReferences.Textures` 数组长度（缺失为 0） |
| `mocVersion` | int \| null | `.moc3` 文件头 `MOC3` 之后的版本字节；拿不到 `null` |
| `source` | str | 固定 `"user"` |
| `paramSource` | str | **扩展**：`cdi3` / `xklive` / `model3` / `none`，标注参数来源与可信层级 |
| `forCard` | str | **扩展，仅当模型目录有 `forCard.txt` 时出现**（去首尾空白的内容）；match 的显式级用它 |

### 1.2 `build_hint(entry_or_model_dir, include_params=True)`

入参既可以是 `models.json` 里的一条 entry（dict），也可以是模型目录路径或 `.model3.json` 路径
（给路径时现场扫描该模型，`preferredModelId` 推导规则与 `scan_library` 一致）。

```jsonc
{
  "names": ["hk416", "hk416_src"],      // name / modelId / 条目 stem / 目录名（去过重）
  "motionGroups": ["Idle", "TapBody", "TapHead"],
  "paramSig": "sha1:b2917765af41e85558581fffddbf59fd5d784546",
  "textureCount": 1,
  "preferredModelId": "hk416_src",
  "params": ["ParamAngleX", "..."],      // 扩展（可选）：排序去重参数表
  "paramSource": "xklive"                // 扩展（可选）：参数来源标注
}
```

- `params` / `paramSource` 是为 §12.4 的「Jaccard ≥ 0.8 + 贴图数相同」和「跨模型可比性降级」加的**可选扩展键**；
  core-v3 的 `LIVE2D_HINT_KEYS` 已包含它们。若某处校验器不允许额外键，可以
  `build_hint(entry, include_params=False)` 或事后删掉这两个键——match 仍能工作，只是退化成只比 `paramSig`。
- 参数为空时：`paramSig: null`、`params: []`、`paramSource: "none"`（这就是「拿不到参数」的标注）。
- 路径不存在 → `FileNotFoundError`；目录里没有 `*.model3.json` / 不是 model3 文件 → `ValueError`。
- 对 `{}` 这类缺字段的 entry 容错，返回空骨架（不抛错）。

### 1.3 `match(card_id, card_manifest, models_index)`

```jsonc
// card_id: 卡 id；card_manifest: 已解析的 manifest（原始或 core 归一化后的都行）
// models_index: scan_library() 的返回值，或直接传 models 列表
{
  "matches": [
    {"modelId": "hk416_src", "score": 100,
     "basis": ["name", "motionGroups", "paramSig", "paramJaccard"],
     "confidence": "high"}
  ]
}
```

- 只读取 manifest 的 `id`、`name`、`contents.live2dHint.{names, motionGroups, paramSig, params, textureCount}`。
- **只把 `score ≥ 20` 的候选放进 `matches`，按 `score` 降序返回全部候选，绝不只留一个「最佳」**；
  同分按 `modelId` 排序。同一 `modelId` 重复出现时只留最高分。
- 结果项固定 4 个键：`modelId` / `score` / `basis` / `confidence`。
- `basis` 取值：`explicit`、`name`、`motionGroups`、`paramSig`（paramSig 相等）、`paramJaccard`（参数 Jaccard + 贴图数）。
- 兼容旧的两参写法 `match(card_manifest, models_index)`（卡 id 取 `manifest["id"]`）。
- 无 `live2dHint` 的卡也能算（只剩 explicit / name 两级；App 是否提示绑定由 core/App 决定）。

### 1.4 扫描规则

```
<models_dir>/<modelId>/<name>.model3.json           # 标准库布局 → modelId = <modelId>
<models_dir>/<cardDir>/live2d/<name>.model3.json     # v2 卡/素材布局 → modelId = <cardDir>
<models_dir>/<name>.model3.json                      # 库根就是模型 → modelId = models_dir 目录名
```

- 递归查找 `*.model3.json`（跳过 `.` 开头目录、`__pycache__`、`node_modules`）。
- `modelId` = 模型根目录相对 `models_dir` 的**顶层目录名**（模型根就是 `models_dir` 时取 `models_dir` 名；
  若该名是通用布局名 `live2d`，则取它的上级目录名，如 `scan_library(".../hk416_src/live2d")`
  → `modelId = "hk416_src"`，与 `build_hint(路径)` 的推导一致）。
  因此 `_cards/hk416_src/live2d/hk416.model3.json` → `modelId = "hk416_src"`，`dir = "hk416_src/live2d"`。
- 同一顶层目录下出现多个 `*.model3.json`（如 `live2d/normal/` 与 `live2d/destroy/` 变体）时，
  只保留**路径最浅**的一个，同深度取路径字典序第一个（见 §8 已知限制）。
- 参数提取过程中引用的 motion 路径只允许落在模型目录内（`..` / 绝对路径会被跳过）。
- 所有 JSON 一律 `encoding="utf-8-sig"` 读取，兼容 BOM（`hk416.xklive.json` 就带 UTF-8 BOM）。

---

## 2. 参数从哪里来（实测后的优先级）

**优先级：`*.cdi3.json` > `*.xklive.json` > `model3.json` Groups + motion3 曲线 > `[]`**

1. **`*.cdi3.json`（标准格式，最强）**：`{"Parameters": [{"Id": "ParamAngleX", ...}, ...]}`。
   优先与 model3 同名的 `<stem>.cdi3.json`，否则取目录下按名排序第一个。读到非空参数即用，
   `paramSource = "cdi3"`。
2. **`*.xklive.json`（VTube Studio 式面捕映射，部分覆盖）**：`Parameters` 每项是
   `{"Input": "FaceAngleX", "Output": "ParamAngleX", ...}` —— **`Output` 才是 Live2D 参数，`Input` 是面捕输入**；
   取 `Output`（缺失再退 `Id`/`Name`），`Name` 顶层字段也用作模型名。`paramSource = "xklive"`。
   真实 `hk416.xklive.json` 给出 17 个参数（只有被映射的那部分，不是完整参数表）。
3. **兜底（弱推断）**：`model3.json` 的 `Groups`（`Target == "Parameter"` 的 `Ids`）
   ∪ `FileReferences.Motions` 引用的 `motions/*.motion3.json` 里 `Curves[].Target == "Parameter"` 的 `Id`。
   缺失/损坏的 motion 文件跳过。`paramSource = "model3"`。
4. 都没有 → `params: []`、`paramSig: null`、`paramSource = "none"`。

**为什么把 cdi3 排在 xklive 前面**：cdi3 是完整权威参数表；xklive 只是「被追踪的映射子集」
（hk416 的例子：motions 里出现约 28 个参数，xklive 只列出 17 个）。两者同时存在时，
只有 cdi3 能代表完整参数集、跨模型可比。本机三个真实模型里没有任何 `.cdi3.json`，
所以实际路径是：hk416 用 xklive（17 个），xya / 春田 用 model3 兜底（28 / 36 个）。

实测（`E:\liveTTS\_cards` 与 `_newbie_test`）：

| 模型 | 目录 | cdi3 | xklive | 实际参数来源 | 参数数 | 动作组 | 贴图 | mocVersion |
|---|---|---|---|---|---|---|---|---|
| HK416 | `_cards/hk416_src/live2d` | 无 | 有（BOM） | `xklive` | 17 | Idle/TapHead/TapBody | 1 | 1 |
| xya | `_cards/xya/live2d` | 无 | 无 | `model3` | 28 | Idle | 2 | 3 |
| 春田/M1903 | `_newbie_test/春田-A整理过/live2d` | 无 | 无 | `model3` | 36 | （空键 `""`，不计） | 1 | 3 |

---

## 3. `paramSig` 的计算与跨模型可比性

```
ids    = sorted(set(去首尾空白后的非空 str 参数 id))   # canonical_params()
payload = "\n".join(ids).encode("utf-8")
paramSig = "sha1:" + hashlib.sha1(payload).hexdigest()  # 40 位小写 hex
```

- 用 `\n` 连接（参数 id 不含换行），排序后与输入顺序无关；`params` 字段与签名用同一份规范列表。
- `params` 为空 → `paramSig = null`（空集合没有可比性，不能拿 `sha1:da39a3ee…` 互相判等）。
- 例：hk416 `sha1:b2917765af41e85558581fffddbf59fd5d784546`；xya `sha1:ef5eaf0f02dd21ead4de0687c1ca444e7d78a834`。

**跨模型不可比时怎么降级**（`paramSource` 分层，match 的指纹级按它加权）：

| 来源 | 含义 | `paramSig` 相等 | Jaccard ≥ 0.8 + 贴图数同 |
|---|---|---|---|
| `cdi3` | 完整权威参数表 | +85（单独即可 high） | +60（单独 medium，叠加名字/动作组可 high） |
| `xklive` | 只覆盖被映射的参数（部分） | +55（单独最多 medium） | +30（单独 low） |
| 外部索引缺 `paramSource`（`unknown`） | 不知道来源，保守处理 | +55 | +30 |
| `model3` | 从 Groups/motions 反推的子集 | **0（不采信）** | **0（不采信）** |
| `none` | 没有参数 | 0 | 0 |

- `model3` 推断出的参数集**不用于指纹匹配**：xya 的 `m01.motion3.json` 与 hk416 的
  `hk416_m01.motion3.json` 参数集完全一样（都是同一套动作模板复制来的），拿它当「指纹」会在
  不同模型间大量误报。这类参数仍保留在 `params` 里供展示，只是指纹权重为 0。
- `xklive` 是「部分但模型自身声明」的参数：签名相等只给 55（medium），叠加任何名字/动作组证据
  才可能到 high；单个 xklive 指纹候选不会被自动当成高置信。
- **Jaccard 的降级**：§12.2 的 `live2dHint` 原本没有 `params` 字段，卡侧只能提供 `paramSig`。
  所以 Jaccard 只在 hint 带扩展 `params` 时可用（`build_hint` 默认会写）；否则指纹级只剩
  `paramSig` 相等这一条。两条都命中时指纹只取**较大**权重，不重复计分。
- 贴图数条件要求卡 `textureCount` 与模型 `textures` 都为整数且相等且 **> 0**
  （两边都是 0 时「相同」没有意义，不算命中）。
- 卡给 `paramSig`、entry 给 `params` 却没给 `paramSig` 时，match 会用同一算法现场从 `params` 计算签名。

---

## 4. 匹配算法（§12.4）

### 4.1 归一化

- 名字/目录名：`NFKC` + `casefold()` + 去掉分隔符 `空白 _ - .`（`normalize_name`）。
  例：`HK-416`、`ＨＫ_４１６`、`hk 416` → `hk416`，与 `hk416` 相等。
- 显式比较（`forCard.txt` / 目录名 vs 卡 id）：`NFKC` + 去掉全部空白 + `casefold()`（大小写不敏感）。
- 动作组：`NFKC` + `strip` + `casefold()`。
- 参数 id：去首尾空白、大小写敏感（Live2D 参数名区分大小写）、去重排序。

### 4.2 四级证据与权重（分数累加，封顶 100）

| 级 | `basis` | 规则 | 加分 |
|---|---|---|---|
| 1 显式 | `explicit` | 模型目录 `forCard.txt` 内容 == 卡 id；或模型目录名（`modelId` / `dir` 顶层或末级目录名）== 卡 id | **+85** |
| 2 名字 | `name` | 卡的 `names` ∪ `id` ∪ `name` ↔ 模型的 `modelId` / `name` / `entry` stem / 目录名，归一化后比较 | 完全相等 **+50**；前缀 **+40**；包含 **+30**（取最强） |
| 3 动作组 | `motionGroups` | 卡 `motionGroups` 与模型 `motionGroups` 的 **Jaccard = \|∩\| / \|∪\| ≥ 0.6** | `15 + 15 × ratio`（四舍五入；0.6→24，1.0→30） |
| 4 指纹 | `paramSig` / `paramJaccard` | `paramSig` 相等；或 参数集合 Jaccard ≥ 0.8 且贴图数相同（>0） | 按 §3 表格（85 / 55 / 0 与 60 / 30 / 0，取较大） |

说明：

- **名字级**的前缀/包含匹配要求短串至少 3 个字符（纯 ASCII）或 2 个字符（含 CJK 等宽字符），
  避免 `"a"` 命中所有模型；短中文名（如 `春田`）因此能作为前缀命中 `春田-A整理过`。
- **动作组级**的分母用并集（Jaccard）而不是卡侧数量：只有一个动作组（如 `["Idle"]`）的卡
  不会仅凭 `Idle` 命中所有带 `Idle` 的模型；`["Idle"]` 对 `["Idle","TapHead","TapBody"]` 只有 1/3，不命中。
- **显式级**额外把 `modelId` 也算作「目录名」：标准库布局里 `modelId` 就是目录名；
  `forCard.txt` 存在与否由 `scan_library` 以扩展字段 `forCard` 带进 entry（外部索引没有该字段时只按目录名判）。

### 4.3 置信度与阈值（`match.py` 顶部常量）

| 规则 | 取值 | 理由 |
|---|---|---|
| 进入 `matches` 的阈值 `MATCH_THRESHOLD` | **20** | 单个动作组命中（≥0.6）最低 24 分、名字包含 30 分、弱指纹 30 分都能进列表作为候选项；纯噪音（0 分）不进。低分候选 `confidence=low`，App 不自动绑定，只展示给用户选 |
| high | **≥ 70** | 显式(85) 单独即高；两个中等证据（名字+动作组 80 / 名字+指纹 105）也高 |
| medium | **40–69** | 名字完全相等(50)、名字前缀(40)、xklive 签名相等(55)、cdi3 Jaccard(60) —— 值得展示，但单条证据不足以无视 |
| low | **< 40** | 泛用证据（动作组、名字包含、xklive Jaccard 30）：只做候选项，App 不自动绑定 |
| 多候选封顶 `AMBIGUOUS_TOP_THRESHOLD` | **60** | §12.4「多个候选且最高分 < 60 → 全部不能给 high」：此时把所有候选压成 **low**，把选择权交给用户（不猜） |
| 动作组最小比例 | **0.6**（Jaccard） | §12.4 给定；分母用并集，理由见上 |
| 参数 Jaccard 最小比例 | **0.8** | §12.4 给定 |
| 名字包含最短长度 | ASCII 3 / CJK 2 | 防止过短串造成误报，同时保留 2 字中文名这条真实线索 |

> 低置信（`low`）候选只展示、不自动绑定，这是 App/CLI 侧的责任；`match` 只负责**算**出全部候选与置信度。
> CLI 建议：仅当 `matches[0].confidence` 为 `high`/`medium`（且不是「多候选最高 < 60」被压成 low）时自动写
> binding；其余情况不写自动绑定。

### 4.4 真实素材上的结果

卡 1（`id=hk416`，`name=HK416`，`live2dHint` = `build_hint(hk416 entry)`）：

```json
{"matches": [
  {"modelId": "hk416_src", "score": 100,
   "basis": ["name", "motionGroups", "paramSig", "paramJaccard"], "confidence": "high"}
]}
```

（`hk416` 是模型名/条目 stem `hk416` 的完全相等，+50；动作组 3/3 一致，+30；xklive 签名相等，+55；
`modelId` 是 `hk416_src`，不等于卡 id，所以没有 `explicit`。若 manifest 的 hint 去掉扩展字段 `params`，
`basis` 为 `["name", "motionGroups", "paramSig"]`，分数仍是 100。）

卡 2（`id=xya`，`name=星野爱`，`live2dHint` = `build_hint(xya entry)`）：

```json
{"matches": [
  {"modelId": "xya", "score": 100, "basis": ["explicit", "name", "motionGroups"], "confidence": "high"}
]}
```

卡 3（毫不相关，`id=nope_xyz`、`name=Nope`，无 hint）→ `{"matches": []}`；
若该类卡只带泛用 `motionGroups: ["Idle"]`，结果只有 `xya`（动作组 Jaccard 1/1=1.0 → 30 分）且 `confidence: "low"`。
`_newbie_test` 上卡名 `春田`（无其它线索）会命中 4 个 `春田-*` 目录（各 40 分），多候选最高 40 < 60 → 全部 `low`。

---

## 5. bindings（§12.5）

```jsonc
{"version": 1,
 "bindings": {
   "hk416": {"modelId": "hk416_full", "confidence": "high",
             "basis": ["explicit", "paramSig"],
             "boundAt": "2026-12-14T08:00:00Z", "source": "packager"}
 }}
```

- `read_bindings(path)`：文件不存在（或空文件）→ `{"version": 1, "bindings": {}}`；
  读取用 `utf-8-sig`（兼容 BOM）；JSON 非法 / 顶层非对象 / `bindings` 非对象 / 某条绑定非对象 → `ValueError`。
- `write_bindings(path, bindings)`：
  - `bindings` 可以是完整文档 `{"version": 1, "bindings": {...}}`，也可以是裸映射 `{card_id: entry}`。
  - **先读磁盘再合并**：别的卡已有绑定原样保留，不覆盖、不丢弃；磁盘文件里其它顶层键也保留。
  - **用户手选优先**：磁盘上同卡条目 `source == "user"` 时，非 user 的写入被跳过；
    新写入是 user 则覆盖（用户改选）；两次 packager 写入以后者为准；读不到 `source` 的新条目按 `packager` 处理。
  - 新条目缺 `boundAt` 自动补当前 UTC 时间（`YYYY-MM-DDTHH:MM:SSZ`）；缺 `source` 补 `"packager"`。
  - UTF-8 **无 BOM**、2 空格缩进、LF、末尾换行；写临时文件后 `os.replace` 原子替换；自动创建父目录。
  - **损坏的现有文件**：`read_bindings` 抛 `ValueError`，`write_bindings` 同样抛错且不覆盖坏文件
    （避免把用户手动维护的绑定冲掉）；调用方应先把坏文件备份/修好。
  - 写入的 `version` 固定为 1。

---

## 6. CLI 接入要点（给 core-v3）

- `match-live2d --card <lcard|dir> --models <dir> --out bindings.json`：
  1. `idx = live2dkit.scan_library(models_dir)`（`FileNotFoundError` → 明确报错 + 退出码 2）；
  2. 读 manifest（原始 dict 或 `core.api.inspect` 归一化结果都行）；
  3. `matches = live2dkit.match(manifest["id"], manifest, idx)["matches"]`；
  4. `report.live2dMatch` 取 `matches[0]` 的 `{modelId, score, basis, confidence}`；
  5. 自动写绑定只在 `matches[0]["confidence"] in ("high", "medium")` 时进行，写
     `{"bindings": {card_id: {modelId, confidence, basis, boundAt, source: "packager"}}}` 交给
     `live2dkit.write_bindings(out_path, ...)`（它会合并，不会冲掉别的卡与用户绑定）；
  6. 全是 `low` 或空 → 不写自动绑定（候选项可由 CLI 输出给用户选）。
- `pack --pmx ... --hint-from <live2d 模型目录>`：
  `hint = live2dkit.build_hint(<模型目录>)`（或 `build_hint(entry)`）；直接写进 `manifest.contents.live2dHint`。
- `models.json` 落盘：`json.dump(scan_library(models_dir), ensure_ascii=False, indent=2)`。

---

## 7. 测试

```powershell
cd E:\liveTTS\cardstudio
$py='D:\VITS更新计划\4_训练工具\vits-upgrade\.venv\Scripts\python.exe'
& $py -m unittest discover -s tests -p "test_live2dkit*.py" -v
```

- `tests/test_live2dkit.py`：真实素材（`_cards`、`_newbie_test`，只读；素材缺失自动 skip）
  —— 扫描、hint、三组 match、paramSig 手算校验、bindings 合并。
- `tests/test_live2dkit_edge.py`：tempfile 合成边界 —— 空目录、无 model3.json、坏 JSON、
  非对象 model3、BOM、cdi3/xklive 优先级、Groups+motions 兜底、无参数标注、moc3 版本、
  forCard / 目录名显式、名字归一化与长度门槛、动作组 Jaccard 边界、指纹分层、多候选封顶、
  bindings 合并 / 用户优先 / 损坏文件 / 原子写。

当前结果：**69 个用例全部通过**（`_cards` 真实素材 14 + `_newbie_test` 3 + tempfile 边界 52）。

---

## 8. 已知限制与偏差

1. **Jaccard 指纹需要卡侧 `params`**：§12.2 的 `live2dHint` 原本只有 `paramSig`；只有 hint 带扩展
   `params` 时 match 才能算 Jaccard（`build_hint` 默认带上）。没有 `params` 时指纹只剩 `paramSig` 相等。
2. **`model3` 兜底参数不参与指纹**：从 Groups/motions 反推的参数集在不同模型间高度雷同（动作模板复用），
   因此权重为 0，只保留在清单里展示。xya 与 春田 这类模型在本算法下主要靠 explicit / name / motionGroups 匹配。
3. **xklive 是部分参数表**：签名相等只给 55 分（medium），单条指纹证据不会判 high；两个都只有
   xklive 且签名相同的模型会一起成为候选，多候选且最高 < 60 时全部压成 low 交给用户选。
4. **外部索引缺 `paramSource`**：无法判断参数来源，保守按 `xklive` 级（55/30）处理，不采信为 high 单独证据。
5. **一个顶层目录只产出一个模型**：同一顶层目录下多个 `model3.json`（如 `live2d/normal` 与
   `live2d/destroy` 变体）只取路径最浅/字典序第一个；`_newbie_test` 的 `春田-B直接拷` 就只扫到 `destroy`。
   正式模型库请用 `<models_dir>/<modelId>/` 的一模型一目录布局。
6. **不扫 `.lcard` zip**：只认目录里的 `*.model3.json`。v2 旧卡内嵌的 live2d 由迁移流程解包后再被扫描。
7. **`textures` 只数 `FileReferences.Textures` 数组长度**，不检查贴图文件是否真实存在，也不解析物理/表情文件。
8. **`mocVersion` 只读版本字节**（magic `MOC3` 后第 5 字节），不校验 moc 完整性；版本字节是什么就写什么（int）。
9. **名字匹配是启发式的**：包含/前缀匹配可能带来低分候选（`confidence=low`，App 不自动绑定）；
   泛用目录名 `live2d` 不参与名字候选，`forCard.txt` / 目录名相等则视为显式。
10. **`forCard` 是 models.json 的扩展字段**：外部/App 生成的 models.json 没有它时，显式级只按目录名
    （`modelId` / `dir`）判断。`paramSource` 同理。
11. **不缓存** `scan_library` 结果；每次匹配读取 `models_index` 在内存中完成，不访问磁盘上的模型目录。
12. **扫描错误只在顶层 `errors` 里**：§12.3 schema 没有错误字段，坏模型被跳过时会多出这个扩展键。
