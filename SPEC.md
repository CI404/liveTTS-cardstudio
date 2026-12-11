# CardStudio 打包契约 SPEC

> 版本：1.0（2026-12-11）
> 状态：冻结，CardStudio 工具链的唯一事实源
> 适用：`cardstudio/core/`（核心引擎）、`cardstudio/gui/`（图形界面）、`cardstudio/tools/`（打包器）、`cardstudio/tests/`、`cli.py`
> 语言：本文件中的「必须 / 应当 / 可以」对应 MUST / SHOULD / MAY

---

## 0. 本文件怎么用

### 0.1 权威优先级

当多处说法冲突时，按下列顺序取事实，**前者覆盖后者**：

1. **本 SPEC**（CardStudio 打包契约，唯一的实现依据）
2. **真实 `.lcard` 样本 + LiveTTS App 代码的实际行为**（可运行、可验证）
3. `E:\liveTTS\docs\LCARD_FORMAT.md`（旧版格式规范，已被本 SPEC 部分修正）
4. 代码注释、历史提交说明、口头约定

`docs/LCARD_FORMAT.md` 与真实样本或 App 代码不一致的地方，统一列在 **附录 B「文档过时点」**。实现方不需要、也不应该再去读那份文档。

### 0.2 证据缩写

| 缩写 | 指向 |
|---|---|
| `DOC:§n` | `E:\liveTTS\docs\LCARD_FORMAT.md` 第 n 节（节标题后的正文） |
| `CM:l` | `E:\liveTTS\entry\src\main\ets\services\CardManager.ets` 第 l 行 |
| `CS:l` | `E:\liveTTS\entry\src\main\ets\services\CardSession.ets` 第 l 行 |
| `IX:l` | `E:\liveTTS\entry\src\main\ets\pages\Index.ets` 第 l 行 |
| `VE:l` | `E:\liveTTS\entry\src\main\ets\services\VitsEngine.ets` 第 l 行 |
| `G2P:l` | `E:\liveTTS\entry\src\main\ets\services\G2P.ets` 第 l 行 |
| `L2D:l` | `E:\liveTTS\entry\src\main\ets\services\Live2DLoader.ets` 第 l 行 |
| `CARDS:l` | `E:\liveTTS\entry\src\main\ets\pages\Cards.ets` 第 l 行 |
| `APPJS:l` | `E:\liveTTS\entry\src\main\resources\rawfile\web\app.js` 第 l 行 |
| `PACK:l` | `E:\liveTTS\tools\pack_lcard.ps1` 第 l 行（现有打包脚本，只作行为参考） |
| `S:xya` / `S:xya2` / `S:hk416` | `_cards/xya.lcard` / `_cards/xya_v2.lcard` / `_cards/hk416_full.lcard` |
| 「文档未规定」 | 三份权威来源都没有写；按实测样本与保守策略处理，并在条目中明确标注 |

### 0.3 三张真实样本的指纹（实测）

| 样本 | 文件大小 | 条目数 | manifest | 外观块 | 语音块 | 根级其他文件 | zip 压缩 |
|---|---|---|---|---|---|---|---|
| `xya.lcard` | 6,141,039 B | 17 | v1 | `contents.live2d` | **无** | `persona.txt` | 全部 deflate(8) |
| `xya_v2.lcard` | 118,702,626 B | 23 | v2 | `contents.avatar`（type=live2d，viewHint=full） | `contents.voice` | `persona.txt`、`lines.json` | 全部 deflate(8) |
| `hk416_full.lcard` | 118,028,125 B | 27 | **v1** | `contents.live2d` | `contents.vits` | `persona.txt`、`lines.json` | 全部 deflate(8) |

三张卡的容器共同点（实测，可作为写入基准）：

- `manifest.json` 都在 zip 根目录；`hk416_full` 的 `manifest.json` 不是第一个条目（第一个是 `lines.json`），App 不关心顺序。
- 条目名全部是**正斜杠**、**纯 ASCII**、**无目录条目**、**无 zip 注释**、**非 zip64**。
- 压缩方法全部是 8（deflate）。
- `xya.lcard` 的 `live2d/` 15 个文件；`xya_v2` 的 `vits/` **只有 5 个文件**；`hk416_full` 的 `vits/` 有 6 个文件（多一个 `vits/lines.json`）。

---

## 1. 容器规则

### 1.1 文件类型、扩展名与 MIME

| 项 | 规则 | 依据 |
|---|---|---|
| 容器 | 标准 **zip**（deflate 或 store），不是自定义二进制格式 | `DOC:§1`；三张样本实测 |
| 扩展名 | **必须** `.lcard`（小写；Windows 显示大小写不敏感，但写入时用小写） | `DOC:§1`；`DOC:§9` |
| 单文件 | 一个 `.lcard` = 一个 zip；**不允许**分卷、不允许加密 | `DOC:§12`；样本实测 |
| MIME | **与 MIME 无关**。不要依赖系统按扩展名关联、不要依赖 `application/zip` 之外的任何 MIME。App 靠 zip 内容 + `manifest.json` 判断，不靠 MIME | `CM:1933-1936`、`CM:2043-2050`；文档未规定 MIME |
| 扩展名校验 | App **手动导入不校验扩展名**（`install(uri)` 只看内容）；公共目录自动同步**只枚举 `.lcard`**（`toLowerCase().endsWith('.lcard')`）。所以打包器**必须**写 `.lcard`，否则自动同步永远发现不了 | `CM:627`、`CM:1933-1936` |
| zip64 | **禁止**（`allowZip64=False`）。单个卡超过 4 GB 时直接报错，不降级 | 样本均非 zip64；`DOC:§12` 建议上限 500 MB |

### 1.2 zip 根布局

| 要求 | 值 | 级别 | 依据 |
|---|---|---|---|
| `manifest.json` 位置 | zip 归档**根目录**，路径必须正好是 `manifest.json` | 必须 | `DOC:§2`；`CM:2044` |
| 文件名大小写 | 必须小写 `manifest.json`（App 在大小写敏感文件系统上按字面拼路径） | 必须 | `CM:2044`；`CM:1559` |
| 文件类型 | 普通文件，不能是目录条目、不能是 0 字节 | 必须 | 实测；App 用 `accessSync` 判存在 |
| 编码 | UTF-8，**无 BOM** | 必须 | 样本实测；BOM 会让 `JSON.parse` 失败（`CM:1559-1562`） |
| 多套一层 | App **容忍恰好一层**包装目录（解压后根下只有一个目录且其中有 `manifest.json`/`card.json` 时下沉一层）。**打包器不得使用包装层**；这是 App 的兼容逻辑，不是契约 | 禁止 | `CM:2024-2041` |
| 额外文件 | 允许（例如 `xklive.json`、`cc_*.cfg`、`vits/tts/`）。App 只按 manifest 和固定路径取文件，多余文件不影响导入 | 允许 | `S:hk416`；`CM:1605`、`CM:1622-1630` |
| 目录条目 | 样本中没有；App 解压时按文件名自动建目录。写入时**不要**生成目录条目；读取时遇到只记警告 | 应当 | `CM:2016`；样本实测 |
| 归档注释 | 不要写；读取时忽略 | 应当 | 样本 `z.comment == b''` |

### 1.3 zip 条目名（这一节直接决定解压后能不能找到文件）

| 规则 | 说明 | 级别 | 依据 |
|---|---|---|---|
| 分隔符 | **只用 `/`**。出现 `\` 会让解压后的目录树/文件名与 manifest 对不上；Windows 的 `ZipFile.CreateFromDirectory` 历史上就写反斜杠 | 必须 | `PACK:112-115`；`CM:1605` 按字面拼路径 |
| 相对路径 | 条目名不得以 `/` 开头、不得带盘符（`C:`）、不得是 UNC（`\\server\share`） | 必须 | `DOC:§12` |
| 穿越 | 任何条目名不得含 `..` 路径段 | 必须 | `DOC:§12` |
| 大小写 | 大小写**敏感、按字面精确匹配**。App 里没有任何大小写归一化（只有 `.lcard` 扩展名判断用了 `toLowerCase`） | 必须 | `CM:1605`、`CM:1622-1630`、`CM:627` |
| 字符集 | 写包时**纯 ASCII**。中文/空格/`#`/`%` 等未经真机验证；样本全部 ASCII | 必须（写）；警告（读） | 样本实测；文档未规定 |
| 空段 | 不得出现 `a//b`、结尾 `/`（目录条目除外，但本契约不写目录条目） | 必须 | 保守处理 |
| 重复名 | 不得有同名条目（解压结果取决于实现，不可依赖） | 必须 | 保守处理 |
| 隐藏垃圾 | 不要打包 `.DS_Store`、`__MACOSX/`、`Thumbs.db` | 应当 | `CM:2032` 会过滤首层 `__MACOSX`，但别依赖 |

**Python `zipfile` 的陷阱（T2 必读）**：在 Windows 上，`ZipInfo.filename` 会把 `\` 规范化成 `/`，读一个坏 zip 时 `namelist()` 可能"看起来正常"。要检测反斜杠，必须用 `ZipInfo.orig_filename` 或直接扫原始 Central Directory 字节。本仓库的 `samples/broken/backslash-name.lcard` 就是用这个方式伪造的，用它做回归测试时注意这一点。

### 1.4 压缩方式、对齐与编码

| 项 | 写入要求 | 读取接受 | 依据 |
|---|---|---|---|
| 压缩方法 | JSON/文本用 `ZIP_DEFLATED`（method 8）；`.ms`、`.png` 这类已压缩数据**可以**用 `ZIP_STORED`（method 0）省 CPU（体积几乎不变） | 8 或 0；其它方法（bzip2/lzma 等）报错 | `DOC:§12`「可用 store 模式」；样本全 deflate |
| 压缩级别 | deflate level 6（默认）即可；样本整体压缩率约 5%–16%（`.ms`/贴图几乎不可压） | 不关心 | 样本实测 |
| 数据对齐 | **无对齐要求**。App 用 `zlib.decompressFile` 整体解压，不做 mmap 偏移读取 | 不关心 | `CM:2016`；文档未规定 |
| 加密 | 不加密（不写 bit 0） | 加密直接拒绝 | `DOC:§12` |
| UTF-8 标志位 | 纯 ASCII 时 bit 11 = 0（样本 flag=0x0000）；不要塞非 ASCII 名 | 不关心 | 样本实测 |
| 时间戳 | 可固定为 `(1980,1,1,0,0,0)` 或真实修改时间；App 不读 | 不关心 | 样本时间戳各异 |

实现策略：`ZIP_STORE_EXTENSIONS = {".ms", ".png"}`（大小写不敏感），其余文件用 deflate；store 只省 CPU，不改变可导入性。

### 1.5 写入参数（可直接抄进 Python）

```python
import json, zipfile

def write_lcard(out_path, entries):
    """entries: [(rel_path, bytes), ...]，rel_path 必须是 ASCII + 正斜杠。
    调用方保证 entries 里已有根级 manifest.json。"""
    with zipfile.ZipFile(out_path, "w", allowZip64=False,
                         compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6) as z:
        for rel, data in entries:
            assert "\\" not in rel and not rel.startswith("/") and ".." not in rel.split("/")
            assert rel.isascii(), "条目名必须是 ASCII"
            zi = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)          # 已知长度，不产生 data descriptor

# manifest 必须是第一个条目（推荐，不强制）：
manifest = json.dumps(manifest_obj, ensure_ascii=False, indent=2).encode("utf-8")
entries = [("manifest.json", manifest)] + other_entries
write_lcard(r"out\myrole.lcard", entries)
```

要点：

- `ensure_ascii=False` 只影响 JSON 里的中文字段（`name`/`subtitle`），这些内容在文件内容里，不在文件名里，是允许的。
- 不要用 `zipfile.ZipFile.write()` 直接传 Windows 路径来生成条目名，自己算相对路径并替换成 `/`。
- 不要写 `z.comment`。
- 单文件 > 4 GB 时 `zipfile` 会抛 `LargeZipFile`，捕获后给用户明确错误，不要偷偷开 zip64。
- 若要对 `.ms`/`.png` 用 store：把该条目的 `zi.compress_type` 改成 `zipfile.ZIP_STORED` 即可；不要为了省 CPU 混入目录条目。

### 1.6 体积与数量（建议值，App 不强制）

| 项 | 建议 | 级别 | 依据 |
|---|---|---|---|
| 解压后总大小 | ≤ 500 MB | 警告线 | `DOC:§12` |
| 文件数 | ≤ 2000 | 警告线 | `DOC:§12` |
| 体积参考 | 纯外观卡约 20 MB；带 TTS 的完整卡约 120 MB | 提示 | `DOC:§12`；`S:xya2` 113 MB |

App 侧**没有**大小/数量上限代码（`CM` 全文无相关判断），所以这些只是打包器的产品约束，不是导入失败原因。

---

## 2. `manifest.json` 字段表

### 2.0 归一化模型（读 v1 / v2 的统一视角）

实现方在内存里只保留一套结构，读入时先归一化：

```
v2 原文                                  归一化结果
contents.avatar {type,entry,viewHint} → avatar {type, entry, viewHint, present}
contents.voice  {dir,sampleRate}      → voice  {dir, sampleRate, present}
contents.live2d {entry,viewHint?}     → avatar {type:"live2d", entry, viewHint, present}
contents.vits   {dir,sampleRate?}     → voice  {dir, sampleRate, present}
contents.persona / contents.lines     → 原样保留（相对路径字符串）
```

判定顺序：`avatar` 存在就**只**看 `avatar`（不再回落 `live2d`）；`voice` 存在就**只**看 `voice`（不再回落 `vits`）。证据：`CM:1500-1509`、`CM:1525-1531`。

### 2.1 顶层字段

| 字段 | 类型 | 必填 | 出现版本 | 取值约束 | App 缺失/非法时的行为 | 依据 |
|---|---|---|---|---|---|---|
| `format` | string | 是 | v1、v2 | 必须正好 `"lcard"` | 报「不是角色卡（format=…，应为 lcard）」，拒绝导入 | `DOC:§3`；`CM:1563-1565` |
| `version` | number | 是 | v1、v2 | 整数 `1` 或 `2`；本契约**禁止** 1.5、`"2"` 等非整数/字符串 | 缺失或 `<1` 报「manifest 缺少合法的 version」；`>2` 报「需要更新的 App」；**代码实际不做整数性检查**（1.5 会被当 v1/v2 混合体放行），打包器必须写整数 | `DOC:§3`；`CM:1566-1572` |
| `id` | string | 是 | v1、v2 | `^[a-z0-9_-]{1,32}$`；另见 §2.2 保留名 | 缺失/空报「manifest 缺少 id」；非法字符报「id「…」不合法…」 | `DOC:§3`；`CM:1573-1578` |
| `name` | string | 是 | v1、v2 | 非空；文档建议 ≤40 字符（App 不校验长度） | 缺失/空报「manifest 缺少 name」 | `DOC:§3`；`CM:1579-1581` |
| `subtitle` | string | 否 | v1、v2 | 展示用，建议 ≤40 字符 | 缺失 → `card.json` 写 `""` | `DOC:§3`；`CM:1674` |
| `author` | string | 否 | v1、v2 | 展示用 | 缺失 → `""` | `DOC:§3`；`CM:1675` |
| `createdAt` | string | 否 | v1、v2 | ISO 8601 UTC，形如 `2026-11-27T13:00:23Z` | **运行时完全不读**；`card.json` 也不保留 | `DOC:§3`；`CM:1664-1686` |
| `contents` | object | 是 | v1、v2 | 至少包含一个内容块；未知块忽略 | 缺失报「manifest 缺少 contents」 | `DOC:§3`；`CM:1582-1584` |
| `checks` | object | 否 | 文档提出 | 文档示例：`{ "path": {"size":n, "sha256":"…"} }` | **完全未实现**：类型定义里没有该字段，App 也不读；打包器**不要写** | `DOC:§3`、`DOC:§13`；`CM:87-97`（无 checks） |
| `minAppVersion` | number | 否 | 文档提出 | 文档期望低于该版本的 App 拒绝 | **未实现**：`CM:95` 有字段声明，但 `validateManifest` 从不读取；打包器**不要写** | `DOC:§3`、`DOC:§10`；`CM:95`、`CM:1556-1648` |

未知顶层字段一律忽略（`JSON.parse` 后按接口取值，多余键不报错）。证据：`CM:1559`、`CM:87-97`。

### 2.2 `id` 专节（错误级，不是建议）

`id` 会**直接变成沙箱目录名**：App 安装时计算 `finalDir = cardsDir + '/' + id`，重名才加 `_1` 后缀。证据：`CM:2093-2099`。

| 规则 | 值 | 级别 | 依据 |
|---|---|---|---|
| 字符集 | 只允许 `a-z`、`0-9`、`_`、`-` | 错误 | `CM:1576` |
| 长度 | 1–32 | 错误 | `CM:1576` |
| 大小写 | 只能小写；`Xya`、`Xya_2` 都会被拒 | 错误 | `CM:1576` |
| 首字符 | 不限制（`-x`、`_x` 合法），但建议用字母开头 | 建议 | 正则本身 |
| 保留名 | 禁止 `builtin`（运行时哨兵值，`vitsDir === 'builtin'` 表示沿用宿主语音）、禁止 `_import`（导入临时目录名） | 错误 | `CM:1439-1440`、`CS:202-204`、`CM:1966` |
| 重名 | 与已安装卡同 id 时，App 会落成 `cards/<id>_1/`，运行时 `card.id` 变成 `<id>_1` | 提示 | `CM:2093-2099`、`CM:1429-1434` |
| 用途 | 目录名、`active.txt` 记录、日志、`card.json` 的 `voice` 字段 | 事实 | `CM:1679`、`CM:1738` |
| 打包器行为 | 非法 id **报错并让用户改**，不要静默截断/清洗（旧脚本 `PACK:61` 会截断到 32 字符，这是反面教材） | 必须 | `PACK:57-64` |

### 2.3 `version` 专节

| 值 | 含义 | App 行为 | 依据 |
|---|---|---|---|
| `1` | v1：`contents.live2d` + `contents.vits`（vits 可选） | 放行，走 `resolveAvatar` / `resolveVoice` 归一化；**但 `voice` 强制检查对所有版本生效**，所以 v1 无语音卡会被拒（见 §5.4） | `CM:1570`、`CM:1610-1618`、`CM:1497-1540` |
| `2` | v2：`contents.avatar` + `contents.voice` | 放行；`card.json.version = "2.0"` | `CM:1677` |
| `>2` | 未来版本 | 拒绝：「这张卡需要更新的 App（格式 vN，本机支持到 v2）」 | `CM:1570-1572`、`CM:1097` |
| 缺失 / `0` / 负数 | 非法 | 拒绝：「manifest 缺少合法的 version」 | `CM:1566-1568` |
| 非整数（1.5）或字符串 | 本契约禁止 | 代码会**放行**（比较运算不校验类型），属于实现漏洞；打包器不得利用 | `CM:1566-1572` |

`SUPPORTED_FORMAT_VERSION = 2`（`CM:1097`）。

### 2.4 `contents.avatar`（v2 外观块）

| 字段 | 类型 | 必填 | 约束 | App 行为（缺省/非法） | 依据 |
|---|---|---|---|---|---|
| `type` | string | 否 | 白名单 `live2d` / `vrm` / `gltf` / `spine`；**当前只实现 `live2d`** | 缺失或空串 → 按 `live2d` 处理；白名单内未实现 → 「暂不支持该外观类型：vrm（当前只支持 live2d）」；白名单外 → 「未知的外观类型」 | `DOC:§4.1`；`CM:1504-1505`、`CM:1595-1600`、`CM:1100-1102` |
| `entry` | string | **是**（只要 `avatar` 对象存在） | 相对卡根目录的入口文件；`live2d` 时必须是 `.model3.json`；不得绝对路径/URL/`..` | 空 → 「外观块缺少 entry（应指向 .model3.json 这类入口文件）」；文件不存在 → 「缺少外观入口文件：…」 | `DOC:§4.1`；`CM:1602-1607` |
| `viewHint` | string | 否 | `bust` / `full` / `auto`；其它值一律按 `auto` | 缺失/拼错 → `auto`；运行时只有 `full` 与「其它」两档：`auto` 当前等价于 `bust` | `DOC:§4.1`、`DOC:§6`；`CM:1475-1480`；`APPJS:49-51` |

补充：

- `avatar` 整块可选：没有它 App 仍能导入（只要语音在），运行时 `card.json.live2d = "builtin"`，即沿用宿主/内置外观。证据：`CM:1668`、`CM:1681`。
- v1 的 `contents.live2d` 也允许写 `viewHint`（`DOC:§7.4`），`resolveAvatar` 会读：`CM:1516`。这是 v1 的扩展字段，不是规范外。
- v1 的 `live2d.entry` 为空时，App 把整块当不存在（不报错）；v2 的 `avatar.entry` 为空则**报错**。这个差异是刻意保留的：`CM:1511-1517`、`DOC:§7.2`。
- **打包器写 v2 时 `viewHint` 必须显式写 `bust` 或 `full`，不写 `auto`**。从 v1 升级且原卡没有 `viewHint` 时，默认写 `bust`（与 `auto` 当前的实际行为一致），GUI 允许用户改成 `full`。

### 2.5 `contents.voice`（v2）与 `contents.vits`（v1）

两者结构完全相同，只有字段名不同：

```jsonc
"voice": { "dir": "vits", "sampleRate": 22050 }   // v2
"vits":  { "dir": "vits", "sampleRate": 22050 }   // v1
```

| 字段 | 类型 | 必填 | 约束 | App 行为 | 依据 |
|---|---|---|---|---|---|
| `voice` / `vits` 块本身 | object | **是**（当前 App 对所有版本） | 二选一；同时存在时 `voice` 优先，`vits` 被忽略 | 都没有 → 「这张卡没有自带语音模型（v2 起语音是必需项）。…」 | `CM:1614-1618`、`CM:1525-1539` |
| `dir` | string | 是 | 相对卡根目录；指向一个**目录**；其下必须有 `text2dur.ms`、`mel2wav.ms`、`meta.json` | 空 → 同上错误；目录不存在 → 报缺 `text2dur.ms`（App 按文件探测，不单独报目录） | `DOC:§4.2`；`CM:1621-1630` |
| `sampleRate` | number | 否 | 正整数；**运行时不读**，实际以 `vits/meta.json` 的 `sample_rate` 为准 | 缺失 → 0，被忽略；与 `meta.json` 不一致也**不报错、不生效** | `DOC:§4.2`；`CM:1529`、`CM:1536`、`CM:1664-1686`（materialize 不写 sampleRate） |

打包器规则（来自实际行为）：

- `sampleRate` 由打包器**从 `vits/meta.json` 的 `sample_rate` 读出后写入**，不要让用户手填。
- 用户在 GUI 手填且与 `meta.json` 不一致时：显示「警告：与 meta.json 不符，已按 meta.json 写入」，最终 manifest 写 meta 的真值。
- 白名单与实测：见 §6.2 `W5001`、§6.3 `I5002`。

### 2.6 `contents.persona` / `contents.lines`

| 字段 | 类型 | 必填 | 约束 | App 行为 | 依据 |
|---|---|---|---|---|---|
| `persona` | string | 否 | **相对路径字符串**（不是内联文本）；空串等同未声明 | 声明了就必须存在，否则「缺少人格文件：…」；**运行时并不读这个路径**（见 §5.4），只读根目录 `persona.txt` | `DOC:§4.3`；`CM:1633-1638`；`CM:1460-1461` |
| `lines` | string | 否 | **相对路径字符串**（不是内联 JSON）；空串等同未声明 | 声明了就必须存在，否则「缺少台词库：…」；**运行时并不读这个路径**，只读 `<voice.dir>/lines.json` | `DOC:§4.3`；`CM:1639-1644`；`IX:1470` |

本契约的取值（规避布局，见 §5）：

```jsonc
"persona": "persona.txt",       // 必须放在根
"lines":   "vits/lines.json"    // 必须指向真正被读取的那份
```

`contents.lines` 写 `"lines.json"`（根目录）也能通过 App 校验，但运行时会读不到（`xya_v2` 的真实缺陷）。打包器不得这样写。

### 2.7 完整示例

**v2（打包器唯一输出形态）**：

```json
{
  "format": "lcard",
  "version": 2,
  "id": "minimal",
  "name": "最小测试卡",
  "subtitle": "CardStudio 夹具",
  "author": "CardStudio",
  "createdAt": "2026-12-11T00:00:00Z",
  "contents": {
    "avatar": {
      "type": "live2d",
      "entry": "live2d/minimal.model3.json",
      "viewHint": "bust"
    },
    "voice": { "dir": "vits", "sampleRate": 22050 },
    "persona": "persona.txt",
    "lines": "vits/lines.json"
  }
}
```

**v1（只读兼容，不输出）**：

```json
{
  "format": "lcard",
  "version": 1,
  "id": "hk416",
  "name": "HK416",
  "contents": {
    "live2d": { "entry": "live2d/hk416.model3.json" },
    "vits": { "dir": "vits", "sampleRate": 22050 },
    "persona": "persona.txt",
    "lines": "lines.json"
  }
}
```

### 2.8 反例（都会在 §6 命中对应错误/警告）

| 反例 | 命中 |
|---|---|
| v2 没有 `contents.voice` | E3006 |
| `id` 为 `星野爱` 或 `Xya` | E2006 |
| `id` 为 `builtin` | E2007 |
| `name` 为空 | E2008 |
| `version` 写 `3` | E2004 |
| `contents.lines` 写 `"lines.json"`（文件只在根） | W3003 / W3004 |
| `contents.persona` 写 `"prompt/persona.txt"` | W3002 |
| 写 `checks` / `minAppVersion` | W2003 / W2004（被忽略，不生效） |
| `voice.dir` 指向 `vits2`，但文件都在 `vits/` | E3008 / E3009 |

---

## 3. 语音目录（`vits/`）文件清单

### 3.1 两个真实样本的实际文件

`xya_v2.lcard` 的 `vits/`（5 个文件，目录名固定为 `vits`）：

| 文件 | 大小（字节） | 说明 |
|---|---|---|
| `vits/text2dur.ms` | 28,114,480 | 文本到时长/隐变量的 MS Lite 模型 |
| `vits/mel2wav.ms` | 92,784,488 | 声码器 MS Lite 模型 |
| `vits/meta.json` | 968 | 模型自描述 |
| `vits/tts/accent_dict.json` | 13,713 | 带声调词典（G2P 用） |
| `vits/tts/kana_phoneme.json` | 9,371 | 假名到音素表（G2P 用） |

`hk416_full.lcard` 的 `vits/`（6 个文件，多一份台词库）：

| 文件 | 大小（字节） | 说明 |
|---|---|---|
| `vits/text2dur.ms` | 28,114,480 | 同上 |
| `vits/mel2wav.ms` | 92,784,488 | 同上 |
| `vits/meta.json` | 960 | 同上 |
| `vits/tts/accent_dict.json` | 13,713 | 同上 |
| `vits/tts/kana_phoneme.json` | 9,371 | 同上 |
| `vits/lines.json` | 8,776 | 与根目录 `lines.json` 内容相同的**运行时实际读取副本** |

结论：`vits/` 的**硬必需**只有 3 个文件（`.ms` × 2 + `meta.json`），`tts/` 与 `lines.json` 是功能性的，`lines.json` 在本契约里升格为必需（因为台词功能只认这一份）。

### 3.2 必需性表

| 文件 | 必需性 | 谁要求 | 缺失后果 | 依据 |
|---|---|---|---|---|
| `text2dur.ms` | **硬必需** | App 导入校验；运行时 `meta.model_text2dur` 通常就是它 | 导入被拒：「缺少语音模型：vits/text2dur.ms」 | `CM:1622-1624`；`VE:328` |
| `mel2wav.ms` | **硬必需** | 同上 | 导入被拒：「缺少语音模型：vits/mel2wav.ms」 | `CM:1625-1627`；`VE:351` |
| `meta.json` | **硬必需** | 运行时先读它，再决定两个 `.ms` 的路径 | 导入被拒：「缺少语音模型元信息：vits/meta.json」 | `CM:1628-1630`；`VE:293-298` |
| `tts/kana_phoneme.json` | 功能必需（建议必备） | G2P 假名规则 | **静默降级**：只走词典路径，未收录词直接跳字，发音变差但不报错 | `G2P:86-93`；`IX:1466` |
| `tts/accent_dict.json` | 功能必需（建议必备） | G2P 声调词典 | **静默降级**：没有声调（`↑↓`），韵律变平但不报错 | `G2P:101-104` |
| `lines.json` | **本契约必需**（有台词时） | 运行时硬编码读取 | 台词数组为空，轻点/长按无预置台词，不报错 | `IX:1470-1474` |
| 其它文件 | 可选 | 无 | 不影响 | 样本实测 |

注意：App 导入校验**硬编码**检查 `text2dur.ms` / `mel2wav.ms` 这两个文件名（`CM:1622-1630`），而运行时读的是 `meta.json` 的 `model_text2dur` / `model_mel2wav`（`VE:328`、`VE:351`）。两个名字必须同时成立：**打包器固定使用 `text2dur.ms`、`mel2wav.ms` 这两个文件名，并让 meta 里的字段指向它们**。

### 3.3 `vits/meta.json` 的真实内容（`xya_v2.lcard` 原文）

```json
{
 "engine": "vits-mobile/v1",
 "name": "星野爱",
 "sample_rate": 22050,
 "hop_length": 256,
 "add_blank": true,
 "n_speakers": 3,
 "speakers": [
  {
   "name": "星野爱",
   "id": 0
  },
  {
   "name": "specialweek",
   "id": 1
  },
  {
   "name": "zhongli",
   "id": 2
  }
 ],
 "symbols": [
  "_",
  ",",
  ".",
  "!",
  "?",
  "-",
  "~",
  "…",
  "A",
  "E",
  "I",
  "N",
  "O",
  "Q",
  "U",
  "a",
  "b",
  "d",
  "e",
  "f",
  "g",
  "h",
  "i",
  "j",
  "k",
  "l",
  "m",
  "n",
  "o",
  "p",
  "r",
  "s",
  "t",
  "u",
  "v",
  "w",
  "y",
  "z",
  "ʃ",
  "ʧ",
  "ʦ",
  "ɯ",
  "ɹ",
  "ə",
  "ɥ",
  "⁼",
  "ʰ",
  "`",
  "→",
  "↓",
  "↑",
  " "
 ],
 "g2p_type": "ja-kana-dict",
 "accent_dict": "tts/accent_dict.json",
 "kana_table": "tts/kana_phoneme.json",
 "model_text2dur": "text2dur.ms",
 "model_mel2wav": "mel2wav.ms",
 "duration_mode": "builtin"
}
```

`hk416_full` 的 meta 只有 `name`（`HK416`）和说话人名字不同，其余字段与上表一致。

### 3.4 `meta.json` 字段表

类型定义见 `VE:17-33`；读取见 `VE:284-375`。

| 字段 | 类型 | 必填 | 取值/示例 | 谁在用 | 缺失/非法后果 | 依据 |
|---|---|---|---|---|---|---|
| `engine` | string | 建议 | `"vits-mobile/v1"` | 当前引擎**不读**，只作来源标记 | 不影响运行；打包器原样保留 | `VE:18` |
| `name` | string | 是 | `"星野爱"` | 状态条/日志/模型名 | 缺失时日志显示 `undefined`，推理仍可跑；打包器应写卡名 | `VE:373` |
| `sample_rate` | number | **是** | `22050`（唯一实测值） | 输出音频采样率、重采样、时长换算 | 缺失/非正整数 → 运行时异常或错误采样率；按 §6 报错 | `VE:422`、`VE:569`、`VE:628` |
| `hop_length` | number | 建议 | `256` | 当前 ArkTS 引擎**不读**（只参与模型转换/时长口径） | 不影响端侧运行；保留用于溯源 | `VE:21` |
| `add_blank` | boolean | **是** | `true` | G2P 决定是否在音素间插 id 0（blank） | 缺失 → `undefined` 按假值处理，音素序列与训练时不一致，发音错乱 | `VE:22`；`IX:1465`；`G2P:299-306` |
| `n_speakers` | number | 建议 | `3` | 只用于日志 | 缺失不影响；建议与 `speakers.length` 一致 | `VE:23`、`VE:373` |
| `speakers` | array | 是 | `[{"name":"…","id":0}, …]` | 取第一个 `id` 作为 `speakerId` | 空数组 → 默认 0，通常可用；id 必须从 0 开始连续 | `VE:24`；`IX:1480` |
| `symbols` | string[] | **是** | 见 §3.3，索引 0 是 `"_"` | 音素 → token id 的映射表 | 空 → 无法合成；`symbols[0]` 不是 `"_"` 时 blank id 0 会映射到别的音素，发音错乱 | `VE:25`；`G2P:56-62`、`G2P:299-306` |
| `g2p_type` | string | 建议 | `"ja-kana-dict"` | 当前 G2P 固定日语，**不读该字段** | 不影响；保留给未来多语种 | `VE:26`；`G2P:31-43` |
| `accent_dict` | string | 建议 | `"tts/accent_dict.json"` | G2P 声调词典的相对路径（相对 meta.json 所在目录） | 文件缺失 → 静默降级（无声调） | `VE:27`；`G2P:101-104`；`IX:1466` |
| `kana_table` | string | 建议 | `"tts/kana_phoneme.json"` | G2P 假名表的相对路径 | 文件缺失 → 静默降级（只走词典） | `VE:28`；`G2P:87-93`；`IX:1466` |
| `model_text2dur` | string | **是** | `"text2dur.ms"` | 运行时加载第一段模型 | 缺失 → `init` 抛错；文件不存在 → `statSync` 抛错 | `VE:30`、`VE:328-348` |
| `model_mel2wav` | string | **是** | `"mel2wav.ms"` | 运行时加载声码器 | 同上 | `VE:31`、`VE:351-370` |
| `duration_mode` | string | 建议 | `"builtin"` | 当前引擎**不读** | 不影响 | `VE:32` |

约定：

- 模型路径字段（`model_text2dur` / `model_mel2wav` / `accent_dict` / `kana_table`）都是**相对 `meta.json` 所在目录**的路径。`VE:296-298` 用 `metaPath` 的目录做前缀。
- 字段顺序无关；多余字段忽略。
- `symbols` 建议直接沿用训练时的 `symbols`，不要重排；`symbols[0]` 固定为 `"_"`，因为 `add_blank` 插入的 blank id 是字面量 `0`（`G2P:299-306`）。

### 3.5 `.ms` 文件

- `.ms` 是 MindSpore Lite 模型（`mindSporeLite.loadModelFromBuffer`，`VE:332`、`VE:354`）。CardStudio **不解析、不转换**模型，只做存在性、大小、文件名一致性校验。
- 打包器不能凭空生成 `.ms`；从 `.pth` 到 `.ms` 的转换属于外部链路（`DOC:§11`），不在本工具链范围。
- `samples/` 里的 `.ms` 是 **1 KB 占位文件（全 0）**，只用于测试「校验 → 打包 → 解包 → 再校验」流程，**不能导入 App 发声**。任何测试都不得声称占位模型可用。

### 3.6 `vits/tts/` 的 G2P 数据

**`kana_phoneme.json`**（`G2P:5-10`）：数组，每行 `{kana, guess, phonemes[]}`。

```json
[
  { "kana": "あ", "guess": "あ", "phonemes": ["a"] },
  { "kana": "い", "guess": "い", "phonemes": ["i"] }
]
```

**`accent_dict.json`**（`G2P:12-21`、`G2P:109-125`）：扁平对象，`entries[]` 每项 `{w, p, g}`。

```json
{
  "entries": [
    { "w": "こんにちは", "p": "k o N n i ʧ i w a", "g": "kana" }
  ]
}
```

两个文件都是**可选**：`G2P.load` 用 `try/catch` 吞掉读取/解析失败（`G2P:93`、`G2P:104`），缺失时发音质量下降但不报错。打包器应当复制原模型自带的这两个文件；缺失时给警告（W3007），不要当错误。

### 3.7 `lines.json` 的结构与位置

**结构**（`CS:49-61`；`IX:1468-1474`）：

```json
{
  "model": "minimal",
  "sample_rate": 22050,
  "lines": [
    {
      "key": "hello",
      "text": "あ",
      "zh": "啊",
      "ids": [0, 15, 0],
      "w_ceil": [1, 3, 1]
    }
  ]
}
```

| 字段 | 类型 | 必需 | 运行时用途 | 依据 |
|---|---|---|---|---|
| `model` | string | 否 | 不读，仅溯源 | `IX:1468-1474` 只取 `.lines` |
| `sample_rate` | number | 否 | 不读 | 同上 |
| `lines` | array | **是** | 台词数组；缺失/解析失败 → 静默空数组 | `IX:1470-1474` |
| `lines[].key` | string | 是 | 触摸部位匹配（`head` / `body` 相关 key）；不匹配时回落到第一条 | `IX:765-783` |
| `lines[].text` | string | 是 | 送 TTS 的日文原文；缺了会在 `entry.text` 处出错/空 | `IX:515-520` |
| `lines[].zh` | string | 建议 | 气泡里的中文对照；空则只显示日文 | `IX:518` |
| `lines[].ids` | number[] | 否 | **当前运行时不使用**（TTS 走 `g2p.textToIds` 现算），保留兼容 PC 预计算 | `IX:562-574`；`CS:54-56` |
| `lines[].w_ceil` | number[] | 否 | **当前运行时不使用**，同上 | 同上 |

**位置（硬规则）**：`lines.json` 必须放在 `<contents.voice.dir>/lines.json`，即 `vits/lines.json`。运行时按 `meta.json` 所在目录拼 `lines.json`（`IX:1450-1451`、`IX:1470`），**不会**读 `contents.lines` 指向的其它位置。

- `contents.lines` 必须写 `"vits/lines.json"`。
- 根目录可以再放一份 `lines.json` 作为「双保险」（`hk416_full` 的做法），但**不能替代** `vits/lines.json`。
- 两份内容必须逐字节一致；不一致时给警告（W3005）。

### 3.8 App 侧实际读取顺序（对照实现）

```
① 读 <voice.dir>/meta.json（CM:1628；VE:293）
② 解析 JSON → ModelMeta（VE:294）
③ 以 meta.json 的目录为前缀（VE:296-298）
④ 读 meta.model_text2dur（默认 text2dur.ms）（VE:328）
⑤ 读 meta.model_mel2wav（默认 mel2wav.ms）（VE:351）
⑥ G2P 读 meta.kana_table 与 meta.accent_dict（IX:1466；G2P:86-107）
⑦ 读 <meta 目录>/lines.json（IX:1470）
```

失败语义：

- ①–⑤ 失败 → 整卡语音加载失败，`CardSession` 保留旧引擎并报错（`CS:348-387`）。
- ⑥ 失败 → 静默降级（无假名表/无声调）。
- ⑦ 失败 → 静默空台词（`IX:1471-1474`）。

### 3.9 打包器应产出的语音目录

```
vits/
├── meta.json
├── text2dur.ms
├── mel2wav.ms
├── lines.json            ← 运行时实际读取（有台词时必需）
└── tts/
    ├── accent_dict.json  ← 建议
    └── kana_phoneme.json ← 建议
```

自定义 `voice.dir`（例如 `voice/`）在语义上允许（`DOC:§2`「目录名不是契约」），但本契约的打包器**固定写 `vits`**，避免 App 硬编码路径与用户手改目录名叠加出问题（`CM:1452` 还有一条「根 `vits/meta.json` 兜底」的老逻辑）。

---

## 4. Live2D 目录与资源引用

### 4.1 文件必需性

| 文件 | 必需性 | 谁要求 | 缺失后果 | 依据 |
|---|---|---|---|---|
| `*.model3.json` | **硬必需** | manifest 的 `avatar.entry` 指向它；App 导入时检查它存在 | 导入被拒：「缺少外观入口文件」 | `CM:1605-1607` |
| `*.moc3` | **硬必需**（由 model3 的 `FileReferences.Moc` 引用） | Live2D 运行时 | App 导入**不检查**；加载外观时才 `statSync` 失败，表现为外观切换失败/黑屏 | `L2D:84-90`、`L2D:156-165` |
| `textures/*.png` | **硬必需**（至少 1 张，由 `FileReferences.Textures[]` 引用） | Live2D 运行时 | 同上 | `L2D:94-102` |
| `*.physics3.json` | 可选；**一旦被 `FileReferences.Physics` 引用就必需** | Live2D 运行时 | 被引用但缺失 → 加载失败 | `L2D:84-90` |
| `motions/*.motion3.json` | 可选；被 `FileReferences.Motions` 引用即必需 | Live2D 运行时 | 被引用但缺失 → 加载失败 | `L2D:116-131` |
| `expressions/*.json` | 可选；被 `FileReferences.Expressions[].File` 引用即必需 | Live2D 运行时 | 同上 | `L2D:104-114` |
| `*_*.wav` / `*.mp3`（动作音效） | 可选；被 `Motions[].Sound` 引用即必需 | Live2D 运行时 | 同上 | `L2D:132-136` |
| `*.xklive.json` | **非必需**，运行时完全不读 | 无 | 无影响；可删 | `S:hk416` 有，`S:xya` 没有；`L2D:63-144` 不读 |
| `cc_*.cfg` | **非必需**，运行时完全不读（FaceRig/自制模型遗留） | 无 | 无影响；可删 | `S:hk416` 有，`S:xya` 没有 |
| `pose3.json` / `userdata3.json` / `displayinfo3.json` | 可选；被同名 `FileReferences` 键引用即必需 | Live2D 运行时 | 引用但缺失 → 加载失败 | `L2D:84-90` |

**重要**：App 的 `validateManifest` 只检查 `avatar.entry` 这一个文件存在（`CM:1605`），**不会**检查 model3 内部引用的 moc3/贴图/物理/动作。因此「导入成功但外观打不开」的坑只能由打包器在打包时递归校验来堵。本契约把这一组检查列为**错误级**（E4003–E4008）。

### 4.2 `model3.json` 的引用解析规则

Live2D 标准：`FileReferences` 里的路径**相对于 `model3.json` 所在目录**。App 的实现完全遵守这一点：

```
baseDir = dirname(entry)                 // 例如 entry = live2d/xya.model3.json → "live2d/"
Moc       → baseDir + "xya.moc3"
Textures  → baseDir + "textures/texture_00.png"
Physics   → baseDir + "xya.physics3.json"
Motions.*[].File  → baseDir + "motions/m01.motion3.json"
Motions.*[].Sound → baseDir + ...
```

证据：`L2D:74-81`（`lastSlash` / `baseDir`）、`L2D:83-138`（逐类字段内联）。

支持的引用键（`L2D:84-138`）：

| 键 | 形态 | 处理 |
|---|---|---|
| `FileReferences.Moc` | string | 内联为 data URL |
| `FileReferences.Textures` | string[] | 逐项内联 |
| `FileReferences.Physics` | string | 内联 |
| `FileReferences.Pose` | string | 内联 |
| `FileReferences.UserData` | string | 内联 |
| `FileReferences.DisplayInfo` | string | 内联 |
| `FileReferences.Expressions[].File` | string | 逐项内联 |
| `FileReferences.Motions.<Group>[].File` | string | 逐项内联 |
| `FileReferences.Motions.<Group>[].Sound` | string | 逐项内联 |

模型里出现上表之外的引用键（例如某些扩展字段）不会被内联，运行时会按原样传给 Web 层，可能 404。打包器应当只允许标准键，遇到未知键给警告（W4001 之外的提示）。

### 4.3 路径规则（打包器最容易错的地方）

| 规则 | 说明 | 级别 | 依据 |
|---|---|---|---|
| 原样保留相对布局 | **不得重命名目录、不得扁平化、不得改 model3.json 里的路径** | 必须 | `L2D:74-81`；`S:hk416` 用 `hk416.4096/` 而不是 `textures/` |
| 大小写 | 引用与包内条目必须逐字符一致（含大小写） | 必须 | `CM:1605`、`L2D:157` 都是字面路径 |
| 分隔符 | model3 里必须用 `/` | 必须 | Live2D 规范；App 按字面拼 |
| 相对性 | 不得写绝对路径、`..`、URL、`data:` | 必须 | 保守处理；App 会直接拼接到沙箱路径 |
| 不修改 model3 | 打包器**不要**重写 model3.json（App 在内存里做内联，磁盘上必须保持原样） | 必须 | `L2D:141` 只在内存 `JSON.stringify` |
| 引用目标必须存在 | 按 `posixpath.normpath(dirname(entry) + "/" + ref)` 解析后必须命中 zip 条目 | 必须 | `L2D:156-165` |

**真实反例（必须保留）**：`hk416.model3.json` 的 `Textures` 是 `"hk416.4096/texture_00.png"`，包内路径就是 `live2d/hk416.4096/texture_00.png`。如果打包器"好心"把它改成 `textures/texture_00.png`，model3 里的引用没改就必然找不到；如果连 model3 一起改，又可能破坏其它引用（绝对/相对混用）。正确做法是**整棵目录原样复制**。

### 4.4 两个样本的 Live2D 布局对比

| 项 | `xya` | `hk416` |
|---|---|---|
| 入口 | `live2d/xya.model3.json` | `live2d/hk416.model3.json` |
| moc3 | `live2d/xya.moc3`（2.1 MB） | `live2d/hk416.moc3`（410 KB） |
| 贴图 | `live2d/textures/texture_00.png`、`texture_01.png` | `live2d/hk416.4096/texture_00.png`（5.1 MB） |
| 物理 | `live2d/xya.physics3.json` | `live2d/hk416.physics3.json` |
| 动作 | `live2d/motions/m01..m10.motion3.json` | `live2d/motions/hk416.json` + `hk416_m01..m09` + `hk416_talking` |
| 额外 | 无 | `hk416.xklive.json`、`cc_hk416.cfg`、`cc_names_hk416.cfg`（运行时都不读） |
| model3 `Version` | 3 | 3 |

两个样本都证明：**目录名 `textures/` 不是契约**，只有 model3 里的引用才是。

### 4.5 打包器 Live2D 自检清单

1. `avatar.entry` 存在，且以 `.model3.json` 结尾（E3015）。
2. 解析 model3 JSON（E4001），确认 `FileReferences` 是对象（E4002）。
3. 递归收集 §4.2 表中的所有引用，逐条解析成包内路径。
4. 任一引用不存在 → E4003–E4008，文案里给出**缺失的包内路径**和**引用它的 model3 字段**。
5. 任一引用是绝对路径/URL/`..`/反斜杠 → E4010/E4011。
6. 大小写不一致但存在近似条目 → E4012（不要自作主张改文件名）。
7. moc3、贴图 0 字节 → E4009。
8. 不要复制 `.DS_Store` 等垃圾；不要删 `xklive.json`/`cc_*.cfg`（可保留，删了也无害）。

## 5. 运行时布局（以真实行为为准）与已知 App 侧缺陷

### 5.1 原则

**打包布局必须以「运行时真正读取的文件路径」为准，不以 `manifest.json` 的声明为准。**

原因：App 的校验层（`validateManifest`）和运行层读取的是两套路径。校验层只检查 `contents.persona` / `contents.lines` 声明的文件存在（`CM:1633-1644`），运行层却把路径写死在别处（`CM:1460`、`IX:1470`）。如果打包器只按 manifest 声明摆文件，会出现「导入成功，但人格/台词静默不生效」——这是最难排查的一类问题。

### 5.2 规避布局（打包器唯一输出布局）

```
myrole.lcard
├── manifest.json
│     contents.persona = "persona.txt"
│     contents.lines   = "vits/lines.json"
│     contents.voice   = { "dir": "vits", "sampleRate": <meta.sample_rate> }
│     contents.avatar  = { "type":"live2d", "entry":"live2d/<model>.model3.json", "viewHint":"bust|full" }
│
├── persona.txt              ← 运行时硬编码读 root/persona.txt（CM:1460）
├── lines.json               ← 可选双保险副本（hk416_full 的做法）
│
├── live2d/                  ← 目录名惯例，按 model3 引用原样保留
│   ├── <model>.model3.json
│   ├── <model>.moc3
│   ├── textures/*.png       ← 或模型自带的任意子目录名（如 hk416.4096/）
│   ├── <model>.physics3.json
│   └── motions/*.motion3.json
│
└── vits/                    ← 目录名固定为 vits
    ├── meta.json
    ├── text2dur.ms
    ├── mel2wav.ms
    ├── lines.json           ← 运行时硬编码读 <voice.dir>/lines.json（IX:1470）★必须有
    └── tts/
        ├── accent_dict.json
        └── kana_phoneme.json
```

### 5.3 规避规则

| 编号 | 规则 | 级别 | 依据 |
|---|---|---|---|
| L1 | `persona.txt` **必须**放在根目录；`contents.persona` 写 `"persona.txt"` | 必须 | `CM:1460-1461` 硬编码 |
| L2 | `lines.json` **必须**放在 `<contents.voice.dir>/lines.json`（默认 `vits/lines.json`） | 必须 | `IX:1450-1451`、`IX:1470` |
| L3 | `contents.lines` **必须**写 `"vits/lines.json"`，指向 L2 那份；不要写 `"lines.json"` | 必须 | 同上；`xya_v2` 反例 |
| L4 | 根目录**可以**再放一份 `lines.json` 双保险；有就必须与 `vits/lines.json` 逐字节一致 | 应当 | `S:hk416` 做法；W3005 |
| L5 | `contents.voice.dir` 固定 `"vits"`，不要在 v1/v2 之间换名字 | 必须 | `CM:1452` 老兜底逻辑也认 `vits` |
| L6 | `contents.avatar.entry` 与包内 model3 路径逐字符一致，不得重写 model3 内容 | 必须 | `L2D:63-144` |
| L7 | `contents.voice.sampleRate` 从 `vits/meta.json` 的 `sample_rate` 读出后写入，不手填 | 必须 | `CM:1529/1536` 不校验；`VE:422` 用 meta 真值 |
| L8 | 不写 `checks` / `minAppVersion`（App 未实现） | 必须 | `CM:87-97`、`CM:1556-1648` |

### 5.4 已知 App 侧缺陷（打包器必须规避）

| # | 现象 | 证据 | 打包器规避方式 | App 修好后可简化成什么 |
|---|---|---|---|---|
| D1 | `contents.lines` **不参与运行时读取**；运行层只读 `<voice.dir>/lines.json`。`xya_v2.lcard` 把 `lines.json` 只放在根目录，于是运行期台词是空数组（导入却成功） | `IX:1450-1451`、`IX:1470-1474`；`S:xya2` 实测无 `vits/lines.json` | 双写：`vits/lines.json` 必须有；`contents.lines` 指向它；根目录可再放一份 | 只保留根 `lines.json`，manifest 写 `"lines.json"` |
| D2 | `contents.persona` **不参与运行时读取**；运行层硬编码读 `root/persona.txt` | `CM:1460-1461`；`CM:1633-1638` 只做存在性校验 | 固定根 `persona.txt`，manifest 写 `"persona.txt"`；不同位置给警告 W3002 | persona 可放任意相对路径，manifest 指哪读哪 |
| D3 | `validateManifest` **对所有版本**强制 voice（v1 也逃不掉），而文档 §7 声称 v1 有宽松兼容 | `CM:1610-1618`；`DOC:§7.2` | 打包器只写 v2 且必带 voice；读 v1 无语音卡时产出**错误级**结论 E3006，文案注明「当前 App 版本会拒绝导入此卡」，不要当合法卡放行 | 恢复「v1 无语音沿用宿主声音」的宽松分支 |
| D4 | 校验层**硬编码**检查 `text2dur.ms` / `mel2wav.ms` 文件名，运行层却按 `meta.model_text2dur` / `model_mel2wav` 读 | `CM:1622-1630` 对比 `VE:328`、`VE:351` | 固定用 `text2dur.ms`、`mel2wav.ms` 两个文件名；meta 的两个字段指回它们 | App 改成按 meta 字段校验，文件名可自定义 |
| D5 | `viewHint = auto` 声称「按 canvas 高宽比猜」，实际 `normalizeHint()` 只认 `full`，`auto` 等价于 `bust` | `APPJS:49-51`；`DOC:§6` 与实现说明 | 打包器永远写显式 `bust` 或 `full`，不写 `auto`（除非用户明确不关心） | `auto` 真正按比例判断后，可以允许省略 |
| D6 | `checks` 的 size/sha256、`minAppVersion` 完全未实现 | `CM:87-97`（无 checks 字段）、`CM:95` 有字段但 `CM:1556-1648` 不读 | 打包器不写这两个字段；需要完整性校验时由 CardStudio 自己另存清单，不塞进 manifest | App 实现后再写 |

**给 GUI 的展示规则**：D1/D2 命中时是**警告**（卡能导入，但功能静默缺失）；D3 命中时是**错误**（当前 App 会拒绝），但必须同时告诉用户「卡结构本身可以解析，是 App 的强制 voice 规则导致不可导入」，避免用户误以为文件损坏。详见 §6.5。

---

## 6. 校验规则

### 6.0 校验器接口约定

核心引擎对外只暴露两种结果，GUI 与 CLI 共用：

```python
# 伪代码，字段名固定，T2/T3 都按这个形状实现
ValidationIssue = {
    "code": "E3009",              # 错误码，见 §9
    "level": "error",             # error / warning / info
    "path": "vits/meta.json",     # 相关包内路径；没有则为 ""
    "message": "缺少语音模型元信息：vits/meta.json",  # 用户可见中文
    "hint": "确认 vits/ 目录完整，或重新从模型目录复制"   # 可选修复建议；可为 ""
}
ValidationReport = {
    "ok": False,                  # 无 error 即 True（warning/info 不影响 ok）
    "parsable": True,             # 结构能否解析（zip + manifest + 必填字段类型；BOM/JSON 失败为 False）
    "importable": False,          # 当前 App 是否会自动导入（见 §6.5）
    "issues": [ ... ],
    "normalized_manifest": { ... } # v2 归一化结果；parsable=False 时为 None
}
```

级别定义：

| 级别 | 含义 | 对 `ok` / `importable` 的影响 |
|---|---|---|
| **错误 error** | 当前 App 会拒绝导入，或导入后必然运行失败/数据损坏；或存在安全风险 | `ok=false`，`importable=false` |
| **警告 warning** | 能导入，但某个功能会静默失效、不符合规范、或未来可能出问题 | 不影响 `ok`；`importable=true` |
| **提示 info** | 优化建议、可忽略的差异 | 不影响 |

**去重与优先级**：一个缺陷只给一个码。如果多条规则会命中同一事实，按 **`缺失 > 非法 > 建议`** 的优先级，只发最靠前的那一条。
具体到语音元信息：**`E3011` 只报「字段缺失」**，**`E5002/E5003/E5004` 只报「字段存在但值非法」**，同一字段不会同时报两种。

补充三条具体优先级：
- moc3 为 0 字节 → 只报 `E4009`，不报 `W4002`（魔数检查）。
- `FileReferences` 非对象（`E4002`）→ 跳过 `I4001`（未引用文件提示），避免刷屏。
- UNC 路径（`\\server\share`）→ 只报 `E6001`，不报 `E6002`（绝对路径）。

校验顺序见 §6.4。**核心引擎应尽量收集全部问题再返回**，不要像 App 那样遇到第一个错误就停——GUI 需要一次看到所有问题。

**素材目录模式（GUI 选择文件夹时）**：目录被视为卡根，**不要求** `manifest.json`（由打包器生成）。此模式跳过 E1xxx；E2xxx 仅在传入 `meta` 时校验 E2005–E2008（见 §6.7），其余不适用；内容块检查复用同一套 E3xxx/E4xxx/E5xxx/W/I 码；`avatar.entry` 由扫描 `*.model3.json` 得到，`id`/`name` 由用户输入或目录名生成后校验。**未显式传入 `meta` 时按 §6.7 跳过 E2005–E2008**；`pack()` 再以 `require_identity=True` 强制校验。打包完成后必须再用 **`.lcard` 模式**对产物跑一次完整校验；两种模式各自产出 `ValidationReport`，通过 `pack()` 的 `report` / `source_report` 一并返回（见 §6.6）。

### 6.1 错误（error）

**文案约定**：本表的「用户可见文案」是 **`message` 正文**，可含 `<...>` 占位符；§9.2 的「默认文案」只作 **`hint` 的来源**，二者不要求逐字相同（`message` 以本表为准，`hint` 以 §9.2 为准）。

| 码 | 检查项 | 判定条件 | 用户可见文案 | 依据 |
|---|---|---|---|---|
| E1001 | 不是 zip | 打不开/截断/文件头不是 `PK` | 这不是一个有效的 .lcard（zip 解压失败）：`<detail>` | `DOC:§1`；`CM:2014-2022` |
| E1002 | 任何位置都没有 manifest | 整个压缩包里都找不到 `manifest.json` | 压缩包里找不到 manifest.json（新格式）或 card.json（旧格式），不是有效的角色卡 | `CM:2043-2050`（App 原文） |
| E1003 | manifest 嵌套过深 | 只有两层及以上子目录里有 `manifest.json`（App 无法定位） | manifest.json 必须放在压缩包根目录（当前在 `<path>`，多套了 `<levels>` 层文件夹，App 找不到） | `CM:2024-2041` 只容忍一层 |
| E1004 | 条目名用反斜杠 | 任一条目 `orig_filename` 含 `\` | 压缩包内路径使用了反斜杠：`<name>`（必须用正斜杠 `/`） | `PACK:112-115`；`CM:1605` |
| E1005 | manifest 带 BOM | 文件前 3 字节为 `EF BB BF`；命中即 **`parsable=False`**（App 的 `JSON.parse` 会失败） | manifest.json 带 UTF-8 BOM，请另存为无 BOM 的 UTF-8 | `CM:1559-1562` |
| E1006 | 条目重名 | 同名条目出现两次及以上 | 压缩包里有重复条目：`<name>` | 文档未规定，按实测/保守处理 |
| E1007 | 条目名是绝对路径 | 以 `/` 开头、`X:` 盘符、`\\` UNC 开头 | 压缩包内路径必须是相对路径：`<name>` | `DOC:§12` |
| E1008 | 条目名含 `..` | 路径段中出现 `..` | 压缩包内路径含 `..`，存在路径穿越风险：`<name>` | `DOC:§12` |
| E1009 | 加密条目 | zip 通用标志位 bit0 = 1 | 压缩包已加密，无法导入 | 文档未规定，按实测/保守处理 |
| E1010 | 不支持的压缩方式 | method 不是 0（store）或 8（deflate） | 不支持的压缩方式：`<method>`（仅支持 deflate / store） | `DOC:§2` |
| E1011 | 空包或 0 字节清单 | 条目数为 0，或 `manifest.json` 大小为 0 | 压缩包为空，或 manifest.json 是 0 字节 | `CM:2044` |
| E2001 | manifest JSON 非法 | `json.loads` 失败 | manifest.json 不是合法 JSON：`<detail>` | `CM:1559-1562` |
| E2002 | format 不符 | 缺失/非字符串/不等于 `lcard` | 不是角色卡（format=`<v>`，应为 lcard） | `CM:1563-1565` |
| E2003 | version 非法 | 缺失/不是整数/小于 1 | manifest 缺少合法的 version | `CM:1566-1568` |
| E2004 | version 过新 | 整数 > 2 | 这张卡需要更新的 App（格式 v`<v>`，本机支持到 v2） | `CM:1570-1572`；`CM:1097` |
| E2005 | id 缺失 | 不是非空字符串 | manifest 缺少 id | `CM:1573-1575` |
| E2006 | id 非法 | 不匹配 `^[a-z0-9_-]{1,32}$` | id「`<id>`」不合法（只允许小写字母、数字、下划线、短横线，≤32 字符） | `CM:1576-1578` |
| E2007 | id 是保留名 | `id` 为 `builtin` 或 `_import` | id「`<id>`」是保留名，请换一个 | `CM:1439-1440`、`CM:1966` |
| E2008 | name 缺失 | 不是非空字符串 | manifest 缺少 name | `CM:1579-1581` |
| E2009 | contents 缺失 | 缺失/不是对象 | manifest 缺少 contents | `CM:1582-1584` |
| E3001 | 空卡 | `contents` 不含任何已知块（voice/vits/avatar/live2d/persona/lines 全缺）。空卡**抑制全部内容块缺失类提示**（E3006、W3001、I3001、I3002），只报 E3001 | 这张卡是空的（外观 / 语音 / 人格 / 台词库都没有） | `CM:1645-1647` |
| E3002 | avatar 缺 entry | avatar 块存在但 entry 缺失或空串 | 外观块缺少 entry（应指向 .model3.json 这类入口文件） | `CM:1602-1604` |
| E3003 | avatar 入口不存在 | 卡根 + entry 路径不存在 | 缺少外观入口文件：`<entry>` | `CM:1605-1607` |
| E3004 | 未知外观类型 | `type` 不在 `live2d/vrm/gltf/spine` | 未知的外观类型：`<type>`（当前只支持 live2d，预留 live2d / vrm / gltf / spine） | `CM:1595-1600` |
| E3005 | 未实现外观类型 | `type` 是 `vrm/gltf/spine` | 暂不支持该外观类型：`<type>`（当前只支持 live2d） | `CM:1595-1600`；`CM:1102` |
| E3006 | 没有语音块 | `contents.voice` 与 `contents.vits` 都不存在 | 这张卡没有自带语音模型（v2 起语音是必需项）。manifest.contents.voice.dir 必须指向含 text2dur.ms / mel2wav.ms / meta.json 的目录。 | `CM:1615-1618` |
| E3007 | voice.dir 为空 | `voice` 或 `vits` 块存在，但 `dir` 缺失、为空串或不是字符串 | 这张卡声明了语音块，但语音模型目录为空；`voice.dir` 必须指向含 `text2dur.ms` / `mel2wav.ms` / `meta.json` 的目录 | `CM:1615-1618` |
| E3008 | 语音目录不存在 | 卡根 + dir 不存在或不是目录 | 语音模型目录不存在：`<dir>` | `CM:1621-1630`；`VE:296-298` |
| E3009 | 语音三件套缺失 | `text2dur.ms` / `mel2wav.ms` / `meta.json` 任一不存在（`<file>` 指明） | 模板一：缺少语音模型：`<dir>/<file>`；模板二（`meta.json`）：缺少语音模型元信息：`<dir>/meta.json` | `CM:1622-1630` |
| E3010 | meta JSON 非法 | `vits/meta.json` 解析失败 | 语音模型元信息不是合法 JSON：`<detail>` | `VE:293-294` |
| E3011 | meta 关键字段缺失 | `sample_rate`/`symbols`/`model_text2dur`/`model_mel2wav` 字段**不存在**（值存在但非法由 E5002–E5004 报） | 语音 meta.json 缺少字段：`<field>` | `VE:17-33`、`VE:294` |
| E3012 | persona 文件不存在 | 声明了非空 persona，但卡根下找不到 | 缺少人格文件：`<persona>` | `CM:1633-1638` |
| E3013 | lines 文件不存在 | 声明了非空 lines，但卡根下找不到 | 缺少台词库：`<lines>` | `CM:1639-1644` |
| E3014 | persona/lines 类型错 | `<field>` 的值不是字符串（数字/对象/数组；`<field>` 取 `persona` 或 `lines`） | contents.`<field>` 必须是相对路径字符串 | `CM:1633-1644` 按 string 处理 |
| E3015 | 入口不是 model3 | `type=live2d` 且 entry 不以 `.model3.json` 结尾 | 外观入口必须是 .model3.json：`<entry>` | `DOC:§4.1`；`CM:1602-1607` |
| E4001 | model3 JSON 非法 | 解析 `.model3.json` 失败 | 外观入口不是合法 JSON：`<entry>`：`<detail>` | `L2D:68` |
| E4002 | 缺 FileReferences | 顶层没有对象型 `FileReferences` | 外观入口缺少 FileReferences：`<entry>` | `L2D:69-72` |
| E4003 | 缺 Moc | `FileReferences.Moc` 指向的文件不在包内 | Live2D 缺 Moc 文件：`<path>`（由 `<entry>` 的 FileReferences.Moc 引用） | `L2D:84-90` |
| E4004 | 缺贴图 | `Textures[]` 任一项不在包内 | Live2D 缺贴图：`<path>` | `L2D:94-102` |
| E4005 | 缺其它单文件 | `Physics/Pose/UserData/DisplayInfo` 引用缺失 | Live2D 缺 `<key>` 文件：`<path>` | `L2D:84-90` |
| E4006 | 缺表情 | `Expressions[].File` 引用缺失 | Live2D 缺表情文件：`<path>` | `L2D:104-114` |
| E4007 | 缺动作 | `Motions.*[].File` 引用缺失 | Live2D 缺动作文件：`<path>` | `L2D:116-131` |
| E4008 | 缺动作音效 | `Motions.*[].Sound` 引用缺失 | Live2D 缺动作音效：`<path>` | `L2D:132-136` |
| E4009 | 资源 0 字节 | `Moc` 或任一贴图为 0 字节 | Live2D 资源是 0 字节：`<path>` | 文档未规定，按实测/保守处理 |
| E4010 | model3 引用绝对路径/URL | 引用以 `/` 开头、盘符、`data:`、`http:`、`file:` | model3.json 引用必须是相对路径：`<ref>` | `L2D:78-80`；`DOC:§12` |
| E4011 | model3 引用越界 | 引用含 `..` 段或反斜杠 | model3.json 引用含 `..` 或反斜杠：`<ref>` | 文档未规定，按实测/保守处理 |
| E4012 | model3 引用大小写不符 | 存在仅大小写不同的包内条目 | model3.json 引用与包内路径大小写不一致：`<ref>` → 实际是 `<actual>` | `L2D:156-165`；`CM:1605` 字面路径 |
| E5001 | `.ms` 是 0 字节 | `text2dur.ms` 或 `mel2wav.ms` 大小为 0 | 语音模型是 0 字节：`<path>` | 文档未规定，按实测/保守处理 |
| E5002 | symbols 非法 | `meta.symbols` **存在**但不是非空数组 | 语音 meta.json 的 symbols 不是非空数组 | `VE:25`；`G2P:56-62` |
| E5003 | sample_rate 非法 | `meta.sample_rate` **存在**但不是正整数 | 语音 meta.json 的 sample_rate 必须是正整数（当前 `<v>`） | `VE:20`；`VE:422` |
| E5004 | 模型路径字段非法 | `model_text2dur` / `model_mel2wav` **存在**但不是非空字符串 | 语音 meta.json 的 `<field>` 不是非空字符串 | `VE:30-31` |
| E5005 | lines JSON 非法 | 解析失败或没有 `lines` 数组 | 台词库不是合法 JSON 或缺少 lines 数组：`<path>` | `IX:1470-1474` |
| E5006 | lines 条目缺字段 | `lines[]` 元素不是对象，或缺 `text`/`key` | 台词库第 `<n>` 条缺少 text 或 key | `IX:515-520`；`CS:49-61` |
| E6001 | 清单路径含反斜杠 | 任一 manifest 路径字段含 `\` | 清单里的路径使用了反斜杠：`<path>`（必须用 `/`） | `CM:1605` |
| E6002 | 清单路径是绝对路径 | 以 `/` 开头、盘符、UNC 开头 | 清单路径必须是相对卡根目录的路径：`<path>` | `DOC:§12` |
| E6003 | 清单路径含 `..` | 路径段出现 `..` | 清单路径含 `..`，存在路径穿越风险：`<path>` | `DOC:§12` |
| E6004 | 清单路径为空/指向目录 | 空串或以 `/` 结尾 | 清单路径为空或指向目录：`<field>` | 文档未规定，按实测/保守处理 |
| E6005 | 清单路径含非法字符 | 含 `< > : " \| ? *` 或控制字符 | 清单路径含非法字符：`<path>` | 文档未规定，按实测/保守处理 |
| E6006 | 清单路径大小写不符 | 存在仅大小写不同的条目 | 清单路径大小写与包内不一致：`<path>` → 实际是 `<actual>` | `CM:1605` 字面路径 |

### 6.2 警告（warning）

> 本表的 `<lines_path>` 指运行时实际读取的 `<voice.dir>/lines.json`，由实现替换为实际路径。

| 码 | 检查项 | 判定条件 | 用户可见文案 | 依据 |
|---|---|---|---|---|
| W1001 | 体积过大 | 解压后总字节 > 500 MB | 解压后约 `<n>` MB，超过建议上限 500 MB，手机上导入/加载可能很慢 | `DOC:§12` |
| W1002 | 文件数过多 | 条目数 > 2000 | 压缩包有 `<n>` 个文件，超过建议上限 2000 个 | `DOC:§12` |
| W1003 | 非 ASCII 条目名 | 任一条目名含非 ASCII 字符 | 条目名含非 ASCII 字符：`<name>`（未在真机验证，建议改成英文） | 文档未规定；样本全 ASCII |
| W1004 | 存在目录条目 | 任一条目 `is_dir()` | 压缩包含目录条目：`<name>`（不是错误，但建议不写目录条目） | 样本实测 |
| W1005 | 垃圾文件 | 含 `.DS_Store`/`__MACOSX/`/`Thumbs.db` | 压缩包含系统垃圾文件：`<name>`，建议删除 | `CM:2032` 只过滤首层 |
| W1006 | manifest 在包装目录 | `manifest.json` 位于唯一一层包装目录内（App 可容忍） | manifest.json 在子目录 `<path>`；App 能导入，但不符合本契约，建议重打包到根目录 | `CM:2024-2041` |
| W2001 | name 过长 | `name` 字符数 > 40 | 卡名超过 40 字符，部分界面会被截断 | `DOC:§3`；App 不校验 |
| W2002 | createdAt 格式异常 | 不是 `YYYY-MM-DDTHH:MM:SSZ` | createdAt 不是 ISO 8601 UTC 格式（仅展示用，不影响导入） | `DOC:§3`；App 不读 |
| W2003 | checks 被忽略 | manifest 含 `checks` | 当前 App 不校验 checks（size/sha256），该字段不会生效 | `CM:87-97`、`CM:1556-1648` |
| W2004 | minAppVersion 被忽略 | manifest 含 `minAppVersion` | 当前 App 不读取 minAppVersion，该字段不会生效 | `CM:95`、`CM:1556-1648` |
| W2005 | 未知顶层字段 | 出现本 SPEC 未列出的顶层键 | 清单含未知字段 `<key>`，将被忽略 | 文档未规定，按实测/保守处理 |
| W3001 | 没有外观块 | `avatar` 与 `live2d` 都不存在 | 这张卡没有自带外观，导入后会沿用宿主/内置外观 | `CM:1668`、`CM:1681`；`DOC:§4.1` |
| W3002 | persona 不在根 | `contents.persona` 不是 `persona.txt` | persona 路径是 `<path>`，但运行时只读根目录 persona.txt，人格不会生效 | `CM:1460-1461`；缺陷 D2 |
| W3003 | lines 未指向语音目录 | `contents.lines` 不等于 `<voice.dir>/lines.json` | 台词库声明为 `<path>`，运行时只读 `<lines_path>`，台词可能不生效 | `IX:1470`；缺陷 D1 |
| W3004 | 缺 lines 镜像 | 声明了 lines，但 `<voice.dir>/lines.json` 不存在 | 缺少运行时实际读取的台词库：`<lines_path>`（当前 App 会静默使用空台词） | `IX:1470-1474`；`S:xya2` 真实缺陷 |
| W3005 | 两份 lines 不一致 | 根 `lines.json` 与 `<voice.dir>/lines.json` 都存在但内容不同 | 两份台词库内容不一致：根 `lines.json` 与 `<lines_path>` | 保守处理；`S:hk416` 两份相同 |
| W3006 | 采样率声明不一致 | `contents.voice.sampleRate`（或 v1 的 `vits.sampleRate`）存在且 ≠ `meta.sample_rate` | manifest 的 sampleRate=`<a>` 与 meta.json 的 `<b>` 不一致（以 meta 为准，打包器将写 `<b>`） | `CM:1529`、`CM:1536`；`VE:422` |
| W3007 | G2P 文件缺失 | `meta.accent_dict` / `meta.kana_table` 未声明时，按约定路径 `<voice.dir>/tts/accent_dict.json`、`<voice.dir>/tts/kana_phoneme.json` 检查；声明了则按声明路径检查；文件不存在 | 语音 G2P 数据缺失：`<path>`（发音质量会下降，但不会报错） | `G2P:86-107` |
| W3008 | symbols[0] 不是 `_` | `meta.symbols[0] != "_"` | 语音 symbols 的第 0 个不是 `_`，blank 音素会映射错 | `G2P:299-306`；样本实测 |
| W3009 | speakers 为空 | `meta.speakers` 为空数组或缺失 | 语音 meta.json 没有 speakers，将默认用说话人 0 | `VE:24`、`IX:1480` |
| W4001 | model3 版本非 3 | `Version` 缺失或 ≠ 3 | 外观 model3.json 的 Version 不是 3（Cubism 3/4 格式），当前样本均为 3 | `S:xya`、`S:hk416` 实测 |
| W4002 | moc3 魔数异常 | moc3 前 4 字节不是 `MOC3` | moc3 文件头不是 MOC3，可能不是有效的 Live2D 模型 | `S:xya`、`S:hk416` 实测 |
| W5001 | 采样率不在白名单 | `meta.sample_rate` 不在 `22050/24000/44100/48000` | 采样率 `<n>` 不在实测白名单内（仅 22050 经过真机验证） | 样本实测；文档未规定 |
| W5002 | ids/w_ceil 长度不一致 | 若存在 `ids`/`w_ceil`，两者长度不同 | 台词库某条的 ids 与 w_ceil 长度不一致（当前运行时不使用这两个字段） | `CS:54-56`；`IX:562-574` |
| W5003 | ids 越界 | 若存在 `ids`，任一 id ≥ `len(symbols)` | 台词库某条的 ids 超出 symbols 范围（当前运行时不使用） | `VE:25`；`G2P:56-62` |

### 6.3 提示（info）

| 码 | 检查项 | 判定条件 | 用户可见文案 | 依据 |
|---|---|---|---|---|
| I1001 | store 压缩 | 使用 method 0 | 使用 store 模式（适合 .ms/贴图，省 CPU） | `DOC:§12` |
| I1002 | manifest 非首条目 | `manifest.json` 不是第一个条目 | manifest.json 不在压缩包第一个条目（App 不关心，无影响） | `S:hk416` 实测 |
| I1003 | zip 注释 | 归档注释非空 | 压缩包含归档注释，App 忽略 | 样本注释为空 |
| I2001 | id 重名 | 目标目录已有同 id 卡 | 已存在 id 为 `<id>` 的卡，导入后会落成 `<id>_1` | `CM:2093-2099` |
| I2002 | 未知 contents 块 | contents 有本 SPEC 未列出的键 | 清单含未知内容块 `<key>`，将被忽略 | `CM:41-52` |
| I2003 | v1 已归一化 | `version == 1` | 检测到 v1 卡，已按 v2 规则归一化（重打包将升级为 v2） | `CM:1497-1540`、`CM:1677` |
| I3001 | 没有 persona | 未声明 persona 或文件为空 | 这张卡没有自带人格，导入后沿用当前人格 | `CS:333-339` |
| I3002 | 没有台词 | 未声明 lines | 这张卡没有预置台词，轻点/长按将使用空台词库 | `IX:1470-1474` |
| I4001 | 未引用文件 | 包内有 model3 未引用的文件 | 包内含 Live2D 未引用文件（如 xklive.json / cc_*.cfg），不影响导入 | `L2D:63-144`；`S:hk416` |
| I4002 | 贴图过多 | `Textures` 数量 > 8 | 外观贴图数量较多（`<n>` 张），低端机显存压力大 | 保守处理 |
| I5001 | .ms 未做格式校验 | 语音块存在且至少有一个 `.ms` 时发出 | 语音模型只校验存在性/大小，未校验是否为有效 MS Lite 模型 | `VE` 不解析格式；`DOC:§11` |
| I5002 | 采样率实测范围 | 能读到合法的 `meta.sample_rate`（含白名单内非 22050 的值） | 当前采样率为 `<n>`；22050 是当前唯一真机实测的采样率 | `S:xya2`、`S:hk416` 实测 |

### 6.4 校验执行顺序

**顺序的语义**：§6.4 的步骤顺序只决定**展示顺序**与**短路边界**，不决定**是否执行**。除前置条件不成立（如 manifest 缺失导致后续无从检查）外，所有规则都要跑完，一次性收集全部问题 —— 这是 GUI 的核心需求。

**前置条件不成立时的行为**：跳过并继续，**不许崩溃**。例如 `manifest.json` 无法定位或读取（缺失 → E1002；存在但 JSON 非法 → E2001）→ 跳过 E2xxx/E4xxx/E5xxx，但仍必须产出对应的顶层错误且 `parsable=False`。

1. zip 能否打开、条目名安全（E1001、E1004–E1011、W1001–W1005）。
2. 定位 `manifest.json`：根目录正常；唯一一层包装目录 → W1006（App 能导入，但不符合契约）；两层及以上 → E1003；任何位置都没有 → E1002。
3. 读 manifest，检查 BOM/JSON（E1005、E2001）。
4. `format` → `version`（E2002–E2004）。
5. `id` → `name` → `contents`（E2005–E2009）；**目录模式未传 `meta` 时跳过 E2005–E2008（见 §6.7）**。
**5.5** 归一化 `avatar`/`voice`（§2.0）；随后检查清单路径安全（E6001–E6006）。
6. `avatar` 阶段：先 `E3001`（空卡），再检查 `E3002–E3005`、`E3015`、`E4001–E4012`。
7. 检查 `voice` 三件套（E3006–E3009）。
8. 解析 `meta.json`，检查字段（E3010、E3011、E5002–E5004）。
9. 检查 `persona`/`lines` 声明（E3012–E3014）。
10. 解析 `lines.json`，检查条目（E5005、E5006、W5002、W5003）。
11. 布局与运行时一致性警告（W3001–W3006）。
12. 体积/优化提示（W2001–W2005、I*）。
13. （可选）`I2001`（id 重名）：依赖**已安装卡目录**，作为可选入参 `target_dir`；未提供时跳过，默认不发（GUI 不传，仅 CLI 使用）。

补充：第 1–5 步的失败会限制后续可检查的范围（例如 manifest 缺失时没有路径可查），但除前置条件不成立外，其余规则必须继续跑完并一次收集全部问题。

### 6.5 「能否解析」与「能否导入」

| 概念 | 定义 | 判据 |
|---|---|---|
| **可解析 parsable** | 结构能被解析器读成归一化 manifest + 文件清单 | zip 可读、manifest JSON 合法且**无 BOM**（E1005 直接 `parsable=False`）、必填字段类型正确；**允许** v1 无语音（voice 归一化为 absent） |
| **可导入 importable** | 当前 App 的 `validateManifest` 会放行 | 在 parsable 基础上：format/version/id/name 合法、voice 三件套存在、avatar 若存在则 entry 存在且 type 已实现、persona/lines 若声明则文件存在 |

**必须区分的真实案例**：`_cards/xya.lcard`（v1，无 voice）

- `parsable = true`：结构完全合法，能解包、能体检、能重打包。
- `importable = false`：当前 App 的 `validateManifest` 无条件要求 voice（`CM:1610-1618`），会拒绝导入。
- GUI 文案必须同时说这两件事，例如：「这张卡结构完整，但当前 App 版本要求角色卡自带语音，因此无法导入；补一份 vits/ 后重打包即可。」
- 错误码用 E3006，级别 error（不是 warning），但在 GUI 里单独归为「可读但不可导入」，不要显示「文件损坏」。

### 6.6 打包返回值（pack）

`pack(meta=None, target_dir=None)` 同时跑「源目录模式」和「产物 .lcard 模式」两次校验，返回值：

```text
pack() -> {
  "ok": bool,
  "out_path": str,
  "bytes": int,
  "entries": int,
  "report": ValidationReport,          # 产物的 .lcard 模式校验；refused 时复用 source_report
  "source_report": ValidationReport,   # 源目录 dir 模式校验
  "error": ValidationIssue | None,     # 打包阶段 E7xxx；不进入 issues 数组
  "cancelled": bool,                   # 可选，默认 False
  "refused": bool                      # 可选，源校验失败拒绝出包时为 True
}
```

- `ok` 为 true 当且仅当写盘成功、`report.ok` 与 `source_report.ok` 都为 true，且 `cancelled=False`、`refused=False`。
- `meta` 是可选入参，键名固定为 **`id` / `name` / `subtitle` / `author` / `view_hint`**；未传时从目录名派生（见 §6.7）。
- `error`：打包/写盘阶段失败时放一条 E7xxx `ValidationIssue`；**不进入** `issues` 数组，也不污染 `report` / `source_report`。
- `cancelled`：用户取消时返回 `{"ok": False, "cancelled": True, ...}`；核心负责删除半成品，**不允许留下不完整文件**。
- `refused`：源目录校验失败时拒绝出包，置 `refused=True`；此时没有产物可校验，**`report` 复用 `source_report`**。
- 输出路径不带 `.lcard` 扩展名时**自动补全**（否则 `DOC:§11` 提到的公共目录自动同步永远发现不了）；`out_path` 返回补全后的最终路径。
- GUI 只强制消费 `report`；`source_report` 供诊断与日志；E7xxx 不塞进 `ValidationIssue`。

### 6.7 目录模式（validate(dir)）

- 签名：`validate(dir, meta=None)`；`meta=` 为可选参数，向后兼容。
- **未显式传入 `meta` 时，跳过 `E2005`–`E2008`（id/name 相关）**：目录模式下 id 从文件夹名派生，中文目录名会派生出非法 id；若此处直接报错，GUI 会在用户还没输入 id 前就禁用打包按钮。
- `pack()` 内部以 `require_identity=True` 强制校验 id/name：**非法 id 绝对打不出包**。
- GUI 在未传 `meta` 时的 id 预检由 GUI 侧完成（见 D.1，属待收敛技术债）；`validate(dir)` 自身不因派生 id 非法而报 E2006，最终以 `pack(require_identity=True)` 为准。
- 传入 `meta` 时按 §2 规则校验 `id`/`name`/`subtitle`/`author`/`view_hint`（`view_hint` 映射到 manifest 的 `viewHint`；键名同 §6.6）。
- 目录模式与 `.lcard` 模式共用 E3xxx/E4xxx/E5xxx/W/I 码；E1xxx 仅 `.lcard` 模式适用；E2xxx 在目录模式下只在传入 `meta` 时校验 E2005–E2008，其余 E2xxx 不适用。

---

## 7. 版本兼容矩阵

### 7.1 读写矩阵

| 形态 | 能否解析 | 当前 App 能否导入 | 归一化结果 | 打包器策略 | 依据 |
|---|---|---|---|---|---|
| **读 v1（无语音）**，如 `xya.lcard` | **能** | **不能**（E3006） | `avatar = {type:"live2d", entry:live2d.entry, viewHint:live2d.viewHint 或 auto, present:true}`；`voice = {dir:"", present:false}`；persona/lines 原样 | 可解包/体检；重打包时必须要求用户补 voice，没有 voice 直接拒绝出包 | `CM:1497-1520`、`CM:1610-1618`；`DOC:§7.2` 与实现不符 |
| **读 v1（带 vits）**，如 `hk416_full.lcard` | **能** | **能** | `live2d → avatar{type:"live2d"}`；`vits → voice{dir,sampleRate}`；其余不变 | 体检 + 可原样重打包；重打包**升级为 v2**（`avatar`/`voice` 字段名替换），内容与文件字节不变 | `CM:1500-1540`、`CM:1677`；`S:hk416` 实测 |
| **读 v2**，如 `xya_v2.lcard` | **能** | **能** | 保持不变；`version=2` | 体检 + 可重新打包；`card.json.version = "2.0"` | `CM:1664-1686`；`S:xya2` 实测 |
| **写 v2**（唯一输出） | — | — | `contents.avatar` + `contents.voice` + `persona` + `lines`；`version=2`；`sampleRate` 来自 meta | 永远写 v2；不写 `checks`/`minAppVersion`；布局按 §5.2 | `DOC:§11`；本 SPEC §5 |

### 7.2 v1 → v2 归一化规则（读入）

| v1 原文 | 归一化为 | 备注 |
|---|---|---|
| `contents.live2d.entry` | `contents.avatar.entry` | 原样字符串 |
| `contents.live2d.viewHint` | `contents.avatar.viewHint` | v1 扩展字段；缺失/非法 → `auto` |
| `contents.live2d` 无 `entry` | 整块视为不存在（`present=false`） | App 老行为，刻意保留：`CM:1511-1517` |
| `contents.vits.dir` | `contents.voice.dir` | 结构相同 |
| `contents.vits.sampleRate` | `contents.voice.sampleRate` | 缺失 → 0（不参与运行时） |
| `contents.persona` / `contents.lines` | 不变 | 语义相同 |
| `version: 1` | 归一化后按 v2 结构处理，但**不修改原文件**；重打包时才写 `version: 2` | `CM:1677` |

### 7.3 写 v2 的硬规则

| 规则 | 说明 | 依据 |
|---|---|---|
| 只写 v2 | 即使输入是 v1，也升级为 v2；不产出 v1 | `DOC:§11` 设计约定；本 SPEC |
| 必须带 voice | 没有 voice 的素材直接拒绝打包（E3006），不生成「不可导入的 v2」 | `CM:1610-1618` |
| `version` 写整数 2 | 不写 `"2"`、不写 `2.0` | `CM:1566-1572` |
| `id` 严格校验为 `[a-z0-9_-]{1,32}` | 非法时报错让用户改；不静默截断 | `CM:1576`；反面教材 `PACK:57-64` |
| `sampleRate` 来自 meta | 不手填；GUI 手填不一致时提示并以 meta 为准 | `CM:1529`；`VE:422` |
| 不写 `checks` / `minAppVersion` | App 不读 | `CM:87-97`、`CM:95` |
| 布局按 §5.2 | `vits/lines.json` 必备；persona 在根 | `IX:1470`、`CM:1460` |

### 7.4 重打包不变量

对一张已有的合法 v2 卡执行「解包 → 重新打包」时，除以下内容外必须逐字节一致：

- `manifest.json`（会重新序列化，键顺序/缩进可能变）；
- 允许新增 `vits/lines.json` 镜像（如果原卡只有根 lines.json，属于修复 W3004）；
- 允许把 `contents.lines` 从 `"lines.json"` 改成 `"vits/lines.json"`（修复 W3003）。

其它所有文件（model3、moc3、贴图、`.ms`、persona、lines 内容）必须保持原字节。T2 的回归测试应对比解包前后每个文件的 SHA-256。

---

## 8. 最小可用素材清单（给用户看）

### 8.1 一次通过需要准备什么

| 类别 | 文件 | 必需 | 说明 |
|---|---|---|---|
| 人格 | `persona.txt` | 建议 | UTF-8 无 BOM；App 运行时只认根目录这个文件名 |
| 台词 | `lines.json` | 可选 | 打包器会复制到 `vits/lines.json` 并让 manifest 指向它 |
| 外观 | `live2d/*.model3.json` + 它引用的 `.moc3`、贴图、物理、动作 | **强烈建议** | 目录整棵复制；不要改 model3 里的相对路径 |
| 语音 | `vits/meta.json`、`vits/text2dur.ms`、`vits/mel2wav.ms` | **必需** | 当前 App 强制要求；没有语音无法导入 |
| 语音 G2P | `vits/tts/accent_dict.json`、`vits/tts/kana_phoneme.json` | 建议 | 缺了能跑，但发音质量下降（静默降级） |

App 允许「只有语音、没有外观」的卡（会沿用内置/宿主外观，W3001），但产品上不推荐；本工具链的 GUI 应在缺少外观时明确提示。

### 8.2 目录树示例（用户素材目录，不含 manifest）

```
我的角色/
├── persona.txt                 ← 人格 prompt（可选，建议有）
├── lines.json                  ← 台词库（可选）
├── live2d/                     ← 外观整棵目录，原样复制
│   ├── myrole.model3.json      ← 必需
│   ├── myrole.moc3             ← 必需（被 model3 的 Moc 引用）
│   ├── myrole.physics3.json    ← 可选（被引用则必需）
│   ├── textures/
│   │   └── texture_00.png      ← 必需（至少一张，路径以 model3 为准）
│   └── motions/
│       └── idle.motion3.json   ← 可选
└── vits/                       ← 语音目录（必需）
    ├── meta.json               ← 必需
    ├── text2dur.ms             ← 必需
    ├── mel2wav.ms              ← 必需
    └── tts/
        ├── accent_dict.json    ← 建议
        └── kana_phoneme.json   ← 建议
```

打包器输出（自动补齐运行时布局）：

```
我的角色.lcard
├── manifest.json               ← 自动生成（version=2，sampleRate 来自 meta）
├── persona.txt                 ← 原样
├── lines.json                  ← 原样（双保险副本，可选保留）
├── live2d/...                  ← 原样
└── vits/
    ├── meta.json
    ├── text2dur.ms
    ├── mel2wav.ms
    ├── lines.json              ← 自动从根 lines.json 复制
    └── tts/...
```

### 8.3 每个文件怎么准备

| 文件 | 从哪里来 | 注意 |
|---|---|---|
| `persona.txt` | 手写 | 一行一个 prompt；参考样本格式「日本語|||簡体字中国語」+ `/no_think`；UTF-8 无 BOM |
| `lines.json` | 手写或旧卡导出 | 顶层必须有 `lines` 数组；每条至少 `key`、`text`；`zh` 建议有；`ids`/`w_ceil` 可省略 |
| `live2d/` | 模型作者发布包 | 整棵目录复制；先确认 `.model3.json` 能打开且引用文件齐全 |
| `vits/*.ms` | `.pth → .ms` 转换链路（外部） | CardStudio 不转换模型；只接受已转换好的 MS Lite 文件 |
| `vits/meta.json` | 转换链路生成 | `sample_rate`、`symbols`、`add_blank`、`model_*` 必须与模型一致 |
| `vits/tts/*.json` | 转换链路生成 | 建议随模型一起复制；缺失只降级发音质量 |

### 8.4 打包器自动完成的事

1. 扫描素材目录，识别 `live2d/*.model3.json`、`vits/meta.json`、`persona.txt`、`lines.json`。
2. 从 `meta.json` 读 `sample_rate`，写入 `contents.voice.sampleRate`。
3. 从目录名/用户输入生成 `id`（严格校验，不合法让用户改）和 `name`。
4. 复制 `lines.json` 到 `vits/lines.json`，manifest 的 `contents.lines` 写 `"vits/lines.json"`。
5. 递归校验 Live2D 引用（§4.5），缺文件直接拒绝出包。
6. 生成 `manifest.json`（version=2，不写 `checks`/`minAppVersion`）。
7. 按 §1.5 写 zip，根级 manifest、正斜杠、ASCII、deflate（或对 `.ms`/贴图用 store）、无目录条目、无 zip64。
8. 出包后再跑一次完整校验：`source_report`（素材目录模式）与 `report`（产物 .lcard 模式）一并返回，GUI 强制展示 `report`。

### 8.5 samples 夹具（T2/T3 用，总计约 40 KB）

| 路径 | 用途 | 期望结果 |
|---|---|---|
| `cardstudio/samples/minimal-src/` | 素材目录（无 manifest），测试「校验 → 打包」 | 全部通过，可打出 `minimal.lcard` |
| `cardstudio/samples/minimal.lcard` | 规范 v2 输出（含 `vits/lines.json`） | 解析 + 导入均通过，无 error/warning |
| `cardstudio/samples/legacy-v1-no-voice.lcard` | xya 形态（v1 无语音） | `parsable=true`、`importable=false`、E3006 |
| `cardstudio/samples/legacy-v1-with-vits.lcard` | hk416 形态（v1 带 vits） | 可解析、可导入；I2003；W3003（旧卡把 lines 声明在根，运行时读 vits 镜像） |
| `cardstudio/samples/broken/missing-manifest.lcard` | 根目录无清单 | E1002 |
| `cardstudio/samples/broken/nested-two-levels.lcard` | 清单在两层子目录 | E1003 |
| `cardstudio/samples/broken/wrapped-one-level.lcard` | 清单在唯一一层包装目录 | W1006（App 能导入，但不符合契约） |
| `cardstudio/samples/broken/backslash-name.lcard` | 条目名用 `\`（Windows 打包 bug） | E1004（注意用 `ZipInfo.orig_filename` 检测） |
| `cardstudio/samples/broken/traversal.lcard` | 清单 entry 含 `../` | E6003 + E1008 |
| `cardstudio/samples/broken/bad-id.lcard` | id 为中文 | E2006 |
| `cardstudio/samples/broken/v2-no-voice.lcard` | v2 无 voice | E3006 |
| `cardstudio/samples/broken/missing-texture.lcard` | model3 引用缺失贴图 | E4004 |
| `cardstudio/samples/broken/case-mismatch.lcard` | 引用大小写不符 | E4012 |

闭环验收（T2 必跑）：

```
校验 minimal-src（source 模式） → 打包成 tmp/minimal.lcard
→ 校验产物（.lcard 模式，必须零 error）
→ 解包
→ 再校验（.lcard 模式，必须零 error）
→ 逐文件 SHA-256 对比解包结果与 minimal-src + 自动镜像文件
```

`samples/` 里的 `.ms` 是 1 KB 占位文件，**不能**用于 App 发声，只能测流程（I5001）。

---

## 9. 错误码表（GUI / CLI 共用）

### 9.1 码段

| 码段 | 范围 | 含义 |
|---|---|---|
| E1xxx | 容器 / zip / 归档 | 打不开、路径不安全、压缩方式不支持 |
| E2xxx | manifest 结构 | JSON、format、version、id、name、contents |
| E3xxx | 内容块与文件存在性 | avatar / voice / persona / lines 的声明与落盘 |
| E4xxx | Live2D | model3 结构与资源引用 |
| E5xxx | 语音模型语义 | `.ms`、meta 字段、lines 结构 |
| E6xxx | 清单路径安全 | 反斜杠、绝对路径、`..`、非法字符、大小写 |
| E7xxx | 打包 / 写盘阶段 | 写盘、源文件名、4 GB 上限、输出路径、IO 兜底（不进入卡片校验） |
| W1xxx–W5xxx | 警告 | 与 E 同段号语义，级别不同 |
| I1xxx–I5xxx | 提示 | 优化建议 |

错误码是**稳定 API**：新增只能追加，不得改号或改语义。文案可以润色，但 `code` 和 `level` 不能变。

### 9.2 错误码总表

> 本表的「默认文案」只作 **`hint` 的来源**；用户可见 `message` 以 §6.1/§6.2/§6.3 为准，二者不要求逐字相同。

| 码 | 默认文案（模板） | GUI 修复建议 |
|---|---|---|
| E1001 | 这不是一个有效的 .lcard（zip 解压失败） | 重新下载/重新打包；确认没有把 `.lcard` 当文本编辑过 |
| E1002 | 压缩包里找不到 manifest.json（新格式）或 card.json（旧格式），不是有效的角色卡 | 确认压缩包根目录有 `manifest.json`，不要多套文件夹 |
| E1003 | manifest.json 必须放在压缩包根目录 | 把内层目录里的文件全部移到根 |
| E1004 | 压缩包内路径使用了反斜杠 | 用正斜杠重新打包；不要用 Windows 资源管理器「发送到压缩文件夹」 |
| E1005 | manifest.json 带 UTF-8 BOM | 另存为「UTF-8 无 BOM」 |
| E1006 | 压缩包里有重复条目 | 去重后重打 |
| E1007 | 压缩包内路径必须是相对路径 | 去掉盘符/开头的斜杠 |
| E1008 | 压缩包内路径含 ..，存在路径穿越风险 | 重新打包，不要手工塞 `../` |
| E1009 | 压缩包已加密，无法导入 | 去掉密码重新打包 |
| E1010 | 不支持的压缩方式 | 使用 deflate 或 store |
| E1011 | 压缩包为空，或 manifest.json 是 0 字节 | 检查源目录 |
| E2001 | manifest.json 不是合法 JSON | 用 JSON 校验器检查；注意尾逗号/中文引号 |
| E2002 | 不是角色卡（format 应为 lcard） | 把 `format` 改成 `"lcard"` |
| E2003 | manifest 缺少合法的 version | 写整数 `2` |
| E2004 | 这张卡需要更新的 App | 升级 App，或让作者导出 v2 |
| E2005 | manifest 缺少 id | 补 `id` |
| E2006 | id 不合法（只允许小写字母、数字、下划线、短横线，≤32 字符） | 改成合法的 ASCII id |
| E2007 | id 是保留名 | 换一个 id |
| E2008 | manifest 缺少 name | 补 `name` |
| E2009 | manifest 缺少 contents | 补 `contents` |
| E3001 | 这张卡是空的 | 至少放外观/语音/人格/台词中的一项 |
| E3002 | 外观块缺少 entry | 指向 `.model3.json` |
| E3003 | 缺少外观入口文件 | 确认 entry 路径与包内文件一致 |
| E3004 / E3005 | 未知/暂不支持的外观类型 | 当前只支持 live2d |
| E3006 / E3007 | 这张卡没有自带语音模型（v2 起语音是必需项） | 补 `vits/` 三件套 |
| E3008 | 语音模型目录不存在 | 检查 `voice.dir` |
| E3009 | 缺少语音模型三件套之一（通用 / `meta.json` 两模板） | 补齐 `text2dur.ms`/`mel2wav.ms`/`meta.json` |
| E3010 | 语音元信息不是合法 JSON | 重新生成 meta.json |
| E3011 | 语音 meta.json 缺字段 | 按 §3.4 补齐 |
| E3012 | 缺少人格文件 | 补 `persona.txt` |
| E3013 | 缺少台词库 | 补 `lines.json` |
| E3014 | persona/lines 必须是相对路径字符串 | 改成字符串路径 |
| E3015 | 外观入口必须是 .model3.json | 改 entry 或补 model3 |
| E4001 | 外观入口不是合法 JSON | 检查 model3.json |
| E4002 | 外观入口缺少 FileReferences | 用 Live2D 工具重新导出 |
| E4003–E4008 | Live2D 资源缺失 | 按提示补齐对应文件，保持相对路径 |
| E4009 | Live2D 资源是 0 字节 | 重新导出/重新复制 |
| E4010 / E4011 | model3 引用是不安全/非法路径 | 改成相对路径，不要 `..`/反斜杠/URL |
| E4012 | model3 引用大小写不一致 | 改成与文件完全一致的大小写 |
| E5001 | 语音模型是 0 字节 | 重新转换/复制 `.ms` |
| E5002 | symbols 非法（不是非空数组） | 重新生成 meta.json |
| E5003 | sample_rate 不是正整数 | 修正 meta.json |
| E5004 | 模型路径字段不是非空字符串 | 补 `model_text2dur`/`model_mel2wav` |
| E5005 | 台词库不是合法 JSON 或缺少 lines 数组 | 修正 lines.json |
| E5006 | 台词库条目缺少 text/key | 补齐字段 |
| E6001–E6006 | 清单路径不安全/不一致 | 按提示改路径 |
| E7001 | 写盘失败：`<path>`（磁盘空间不足 / 无权限 / 文件被占用） | 检查磁盘剩余空间与输出目录权限；关闭占用该文件的程序后重试 |
| E7002 | 源文件名含非 ASCII 字符：`<name>`（压缩包条目名必须是 ASCII） | 把该文件/目录改成英文或数字后重试。这是错误而不是警告：Live2D 的 model3.json 按文件名引用贴图/动作，改名必须递归重写引用；本版不做自动改名，宁可明确报错，也不静默产出外观坏掉的卡。「自动改名 + 重写引用」是 P2 待办，当前未实现。 |
| E7003 | 单文件或总解压体积超过 4 GB（本格式不使用 zip64） | 精简素材或拆分内容；本格式上限 4 GB，不支持 zip64 |
| E7004 | 输出路径非法：`<path>`（与源目录重叠 / 指向目录 / 与源文件相同） | 换一个输出目录/文件名；不要写进源素材目录，也不要覆盖输入卡 |
| E7005 | 写盘时发生未预期的 IO 异常：`<detail>` | 查看诊断日志与磁盘状态后重试；持续失败请反馈 |

> **E7xxx 的定位**：它们是 `pack()` 的打包/写盘阶段错误，不属于 `validate()` 的 `ValidationIssue`，因此**不进入 §6 的三张校验表**（校验规则仍是 96 条）。GUI/CLI 用同一套码表与展示逻辑处理它们。
>
> **E7002 为什么是错误**：Live2D 的 `model3.json` 按文件名引用贴图/动作，自动改名必须递归重写 model3 里的所有引用；本版**不做自动改名**，所以宁可明确报错让用户把素材名改成英文/数字，也不静默产出外观坏掉的卡。「自动改名 + 重写引用」列为 **P2 待办，当前未实现**。

### 9.3 警告与提示码

警告码（W1001–W5003）与提示码（I1001–I5002）的判定条件与文案见 §6.2 / §6.3，和错误码共用同一套 `ValidationIssue` 结构。它们**不影响** `ok` / `importable`，GUI 用黄色（warning）或灰色（info）展示。

### 9.4 CLI / GUI 输出约定

```json
{
  "ok": false,
  "parsable": true,
  "importable": false,
  "issues": [
    {"code": "E3006", "level": "error", "path": "manifest.json",
     "message": "这张卡没有自带语音模型（v2 起语音是必需项）。...",
     "hint": "补一份 vits/ 后重新打包"}
  ]
}
```

CLI 退出码：

| 退出码 | 含义 |
|---|---|
| 0 | 校验通过（无 error；warning/info 允许） |
| 1 | 校验失败（至少一个 error） |
| 2 | 命令行参数错误 |
| 3 | IO 错误（文件不存在/无权限/写盘失败） |

GUI 展示顺序：error → warning → info；同一级别按 code 升序。每条显示 `code + message`，`hint` 放展开区。不要只显示第一条错误（App 的坏习惯），也不要把 warning 渲染成红色。

**打包按钮阻塞条件**：错误数 > 0，或 `id` 非法，或输出路径为空，或（无 error 但 `importable=False`）→ **禁用**，并在按钮旁写明原因。`warning` / `info` **不阻塞**。

**配色与符号**：

| 级别 | 颜色 | 符号 |
|---|---|---|
| 错误 | `#B3261E`（深）/ `#D32F2F`（浅） | ✖ |
| 警告 | `#8A5A00`（深）/ `#D99900`（浅） | ▲ |
| 提示 | `#4A4A4A` | ⓘ |

**校验面板**：

- 出包后展示**产物报告**（替换源报告），并标注「产物已重新校验」；**不要求**保留历史报告。
- `refused=True` 时没有产物：面板显示源报告，并标注「源校验未通过，未出包」，**不要**显示「产物已重新校验」。
- `hint` **不得**堆在列表行内，必须放在行内「展开建议」或详情区。
- 校验器内部异常**不得伪造错误码**，只在引导区显示异常与堆栈提示。
- `I2001`（同 id 卡已存在）依赖 `target_dir`：**GUI 不会触发，仅 CLI 可用**。

---

## 附录 A：契约常量（代码可直接引用）

```json
{
  "supported_format_versions": [1, 2],
  "write_format_version": 2,
  "id_pattern": "^[a-z0-9_-]{1,32}$",
  "reserved_ids": ["builtin", "_import"],
  "avatar_types_known": ["live2d", "vrm", "gltf", "spine"],
  "avatar_types_supported": ["live2d"],
  "view_hints": ["bust", "full", "auto"],
  "view_hint_default": "auto",
  "sample_rate_whitelist": [22050, 24000, 44100, 48000],
  "sample_rate_tested": [22050],
  "voice_required_files": ["text2dur.ms", "mel2wav.ms", "meta.json"],
  "voice_lines_file": "lines.json",
  "persona_file": "persona.txt",
  "manifest_path": "manifest.json",
  "limits": {
    "warn_uncompressed_bytes": 524288000,
    "warn_file_count": 2000
  },
  "zip": {
    "method_deflate": 8,
    "method_store": 0,
    "allow_zip64": false,
    "name_charset": "ascii",
    "forward_slash_only": true,
    "directory_entries": false,
    "zip_store_extensions": [".ms", ".png"]
  },
  "pack": {
    "source_name_charset": "ascii",
    "max_total_uncompressed_bytes": 4294967296,
    "auto_rename_and_rewrite_refs": false
  }
}
```

## 附录 B：文档过时点（`LCARD_FORMAT.md` vs 真实样本 / App 代码）

| # | 文档说法 | 实际情况 | 证据 |
|---|---|---|---|
| B1 | DOC:§4.2 说 voice 自 2026-11-28 起强制必需；DOC:§11 又说「强烈建议」，允许无语音降级 | 代码对**所有版本**无条件强制 voice，没有降级分支；v1 无语音卡会被拒 | `CM:1610-1618`；`DOC:§4.2`、`DOC:§11`、`DOC:§7.2` |
| B2 | DOC:§9/DOC:§13 说 ArkTS 侧尚未把 `viewHint` 传给渲染层（「待实现」） | 已实现：`applyLive2dNow` 把 `card.viewHint` 传给 `reloadModel(url, hint)` | `IX:1876-1882`；`APPJS:287-291`；`DOC:§9`、`DOC:§13` |
| B3 | DOC:§4.3/DOC:§2 暗示 `lines.json` 放根目录即可 | 运行层只读 `<voice.dir>/lines.json`；根目录那份不参与加载 | `IX:1470`；`S:xya2` 实测 |
| B4 | DOC:§4.3 说 persona 是「相对根目录的路径」，暗示可任意放 | 运行层硬编码 `root/persona.txt`，声明的路径只用于校验 | `CM:1460-1461` |
| B5 | DOC:§3/DOC:§13 说 `checks` 至少校验 size（注释里「有 sha256 就校验 sha256」） | 完全未实现，类型定义里都没有 `checks` | `CM:87-97`、`CM:1556-1648` |
| B6 | DOC:§3/DOC:§10 说 `minAppVersion` 不满足会拒绝 | 字段只声明不读取，未实现 | `CM:95`、`CM:1556-1648` |
| B7 | DOC:§6 说 `auto` 会「按 canvas 高/宽 ≥ 1.65 判断是否当全身立绘」 | 实际 `normalizeHint()` 只认 `full`，`auto` 等价 `bust` | `APPJS:49-51` |
| B8 | DOC:§12 建议 500 MB / 2000 文件上限 | App 没有任何大小/数量校验代码 | `CM` 全文；`DOC:§12` |
| B9 | DOC:§11 说 PC 打包工具「不开发，只约定」 | 本文档就是 CardStudio 的打包契约，已进入实现阶段 | 本 SPEC 背景；`DOC:§11` |
| B10 | DOC:§0 说 v2 起 voice 强制，但 `hk416_full.lcard` 是 v1 且带语音 | v1 扩展（`contents.vits`）实际存在并被 App 接受；「voice 是 v2 新概念」不准确 | `S:hk416`；`CM:1532-1539` |
| B11 | DOC:§9 说「① 扩展名检查（.lcard / .zip 都接受）待实现」 | `install()` 完全不做扩展名检查；只有公共目录同步按 `.lcard` 枚举 | `CM:1933-1936`、`CM:627` |
| B12 | DOC:§3 的 `checks` 示例带具体 size，容易被当成必填 | 该字段不存在于类型定义，写了也被忽略 | `CM:87-97`；W2003 |

## 附录 C：打包器最容易做错的三件事

### C1. 只按 manifest 声明摆文件，忽略运行时真实读取路径

- **错法**：把 `lines.json` 只放根目录、manifest 写 `"lines.json"`（`xya_v2.lcard` 的现状）；把 `persona.txt` 放到 `prompt/` 子目录。
- **后果**：App 导入成功，但台词为空、人格不生效，用户以为卡坏了，日志里也没有错误。
- **正确**：按 §5.2 布局；`vits/lines.json` 必须有；`persona.txt` 必须在根；校验器把 W3002/W3003/W3004 显示出来。

### C2. 重命名/扁平化 Live2D 目录，或改写 model3.json 里的路径

- **错法**：看到 `hk416.4096/` 觉得不规整，统一改成 `textures/`；或者把 `model3.json` 里的 `"Textures": ["textures/..." ]` 批量替换成新目录。
- **后果**：只要漏改一处（moc3/physics/motion/sound），App 导入仍成功，但外观加载失败；这类错误在手机上极难定位。
- **正确**：Live2D 整棵目录原样复制，不碰 model3 内容；打包时递归解析所有引用（§4.5），逐条核对包内路径（含大小写）；发现缺失直接报 E4003–E4008。

### C3. 用 Windows 的 zip API 直接压目录

- **错法**：`Compress-Archive` / `ZipFile.CreateFromDirectory` / 资源管理器右键压缩。
- **后果**：可能写出反斜杠条目（`live2d\xya.moc3`）、目录条目、外层包装目录，甚至把 `.lcard` 自身压进去。App 解压后路径对不上，报「缺少外观入口文件」或直接找不到 manifest。
- **正确**：按 §1.5 手工构造条目，条目名自己算相对路径并替换成 `/`；manifest 放根；ASCII；不写目录条目；`allowZip64=False`；出包后用 zipfile 再读一遍做断言（`orig_filename` 检查反斜杠）。

## 附录 D：实现对照速查

| 实现点 | 固定值 / 规则 | 依据 |
|---|---|---|
| 支持的 manifest 版本 | 1、2；>2 拒绝 | `CM:1097` |
| 写出版本 | 2 | 本 SPEC |
| id | `^[a-z0-9_-]{1,32}$`，保留 `builtin`/`_import` | `CM:1576`、`CM:1439-1440`、`CM:1966` |
| 外观类型 | 已知 live2d/vrm/gltf/spine；实现 live2d | `CM:1100-1102` |
| viewHint | bust/full/auto；非法→auto；auto≡bust | `CM:1475-1480`、`APPJS:49-51` |
| 语音必需文件 | text2dur.ms / mel2wav.ms / meta.json | `CM:1622-1630` |
| 语音必需块 | voice（v2）或 vits（v1），所有版本强制 | `CM:1610-1618` |
| 台词实际路径 | `<voice.dir>/lines.json` | `IX:1470` |
| 人格实际路径 | `root/persona.txt` | `CM:1460` |
| 容器 | zip，根 manifest，正斜杠，ASCII，deflate（或对 .ms/贴图 store），无目录条目，非 zip64 | 样本实测；`PACK:112-130` |
| 体积建议 | 500 MB / 2000 文件 | `DOC:§12` |
| 打包阶段错误 | E7001–E7005：写盘 / 源文件名 ASCII / 4 GB 上限 / 输出路径 / IO 兜底；不进入卡片校验 | §9.2 |
| 源文件名 | 必须 ASCII；自动改名 + 重写引用未实现（P2） | §9.2 E7002 |
| 打包返回值 | `report`（产物 .lcard 模式）+ `source_report`（源目录模式）；GUI 只强制消费 `report` | §6.6 |
| 核心规则实现 | `core/rules.py`：1,788 行，96 条规则函数 | core-engine 交付 |
| GUI 实现 | `gui/*`：10 个文件 | gui-builder 交付 |
| 测试 | `tests/`：221 个测试 | core-engine 交付 |

### D.1 实现收敛要求（冻结后仍需修）

- `id` 的归一化（`My Card 2026!` → `my_card_2026`）与合法性校验，**只允许 `core` 提供一处实现**：`core.manifest.normalize_id`。
- `normalize_id` 只用于从目录名派生**建议 id**（GUI 可编辑），**不用于放宽** `meta.id` / manifest 的合法性校验；`pack(require_identity=True)` 仍严格报错，不静默清洗非法 id。
- GUI 当前另有一份等价实现，属技术债，须在后续版本收敛为调用 core，避免两处规则漂移。

---

（完）

