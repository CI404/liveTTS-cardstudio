# -*- coding: utf-8 -*-
"""校验码的中文 message / hint 映射表。

文案来源与拆分原则（SPEC 9.1：码是稳定 API，新增只能追加，不得改号或改语义）：

* ``level``：由码段决定，E 段 = error，W 段 = warning，I 段 = info。
* ``message``：逐字取自 SPEC §6.1 / §6.2 / §6.3 的「用户可见文案」列。
  SPEC 里写成「同上」的条目（E3007）按 §9.2 的同一行语义补全为独立文案。
* ``hint``：逐字取自 SPEC §9.2「GUI 修复建议」列；该表把多个码合并成一行时
  （E3004/E3005、E3006/E3007、E4003–E4008、E6001–E6006），同组的码共用同一条 hint。
  W / I 段在 §9.2 没有 hint，取 §6.2 / §6.3「依据」列的可操作建议，或留空。

``message`` 里的 ``{xxx}`` 是占位符，由 :func:`issue` 用规则函数传入的字段格式化。

旧 96 条 SPEC 校验码 + 5 条 E7xxx 打包码（共 101 条）是稳定接口，原样保留；
CardStudio 2.0 的卡 v3 校验追加 9 条（E8001–E8006 / W8001–W8002 / I8001），
统一放在 ``_V3_*_MESSAGES`` 表里；CardStudio 2.2 的角色语言校验再追加 4 条
（E8101 / E8103 / E8104 / W8102），放在 ``_LANGUAGE_*_MESSAGES`` 表里。
"""

from dataclasses import dataclass


LEVEL_ERROR = "error"
LEVEL_WARNING = "warning"
LEVEL_INFO = "info"

#: 展示顺序（SPEC §9.4：error → warning → info）
LEVEL_ORDER = {LEVEL_ERROR: 0, LEVEL_WARNING: 1, LEVEL_INFO: 2}


@dataclass(frozen=True)
class ErrorDef:
    """一个校验码的默认定义。"""

    code: str
    level: str
    message: str
    hint: str


# ---------------------------------------------------------------------------
# 错误（SPEC §6.1，59 条）
# ---------------------------------------------------------------------------

_ERROR_MESSAGES = {
    # --- E1xxx 容器 / zip / 归档 ---
    "E1001": (
        "这不是一个有效的 .lcard（zip 解压失败）：{detail}",
        "重新下载/重新打包；确认没有把 `.lcard` 当文本编辑过",
    ),
    "E1002": (
        "压缩包里找不到 manifest.json（新格式）或 card.json（旧格式），不是有效的角色卡",
        "确认压缩包根目录有 `manifest.json`，不要多套文件夹",
    ),
    "E1003": (
        "manifest.json 必须放在压缩包根目录（当前在 {path}，多套了 {depth} 层文件夹，App 找不到）",
        "把内层目录里的文件全部移到根",
    ),
    "E1004": (
        "压缩包内路径使用了反斜杠：{name}（必须用正斜杠 `/`）",
        "用正斜杠重新打包；不要用 Windows 资源管理器「发送到压缩文件夹」",
    ),
    "E1005": (
        "manifest.json 带 UTF-8 BOM，请另存为无 BOM 的 UTF-8",
        "另存为「UTF-8 无 BOM」",
    ),
    "E1006": (
        "压缩包里有重复条目：{name}",
        "去重后重打",
    ),
    "E1007": (
        "压缩包内路径必须是相对路径：{name}",
        "去掉盘符/开头的斜杠",
    ),
    "E1008": (
        "压缩包内路径含 ..，存在路径穿越风险：{name}",
        "重新打包，不要手工塞 `../`",
    ),
    "E1009": (
        "压缩包已加密，无法导入",
        "去掉密码重新打包",
    ),
    "E1010": (
        "不支持的压缩方式：{method}（仅支持 deflate / store）",
        "使用 deflate 或 store",
    ),
    "E1011": (
        "压缩包为空，或 manifest.json 是 0 字节",
        "检查源目录",
    ),
    # --- E2xxx manifest 结构 ---
    "E2001": (
        "manifest.json 不是合法 JSON：{detail}",
        "用 JSON 校验器检查；注意尾逗号/中文引号",
    ),
    "E2002": (
        "不是角色卡（format={value}，应为 lcard）",
        "把 `format` 改成 `\"lcard\"`",
    ),
    "E2003": (
        "manifest 缺少合法的 version",
        "写整数 `3`（v2 卡仍可正常读取）",
    ),
    "E2004": (
        "这张卡需要更新的 App（格式 v{value}，本机支持到 v3）",
        "升级 App，或让作者导出 v2",
    ),
    "E2005": (
        "manifest 缺少 id",
        "补 `id`",
    ),
    "E2006": (
        "id「{id}」不合法（只允许小写字母、数字、下划线、短横线，≤32 字符）",
        "改成合法的 ASCII id",
    ),
    "E2007": (
        "id「{id}」是保留名，请换一个",
        "换一个 id",
    ),
    "E2008": (
        "manifest 缺少 name",
        "补 `name`",
    ),
    "E2009": (
        "manifest 缺少 contents",
        "补 `contents`",
    ),
    # --- E3xxx 内容块与文件存在性 ---
    "E3001": (
        "这张卡是空的（外观 / 语音 / 人格 / 台词库都没有）",
        "至少放外观/语音/人格/台词中的一项",
    ),
    "E3002": (
        "外观块缺少 entry（应指向 .model3.json 这类入口文件）",
        "指向 `.model3.json`",
    ),
    "E3003": (
        "缺少外观入口文件：{entry}",
        "确认 entry 路径与包内文件一致",
    ),
    "E3004": (
        "未知的外观类型：{type}（当前只支持 live2d，预留 live2d / vrm / gltf / spine）",
        "当前只支持 live2d",
    ),
    "E3005": (
        "暂不支持该外观类型：{type}（当前只支持 live2d）",
        "当前只支持 live2d",
    ),
    "E3006": (
        "这张卡没有自带语音模型（v2 起语音是必需项）。"
        "manifest.contents.voice.dir 必须指向含 text2dur.ms / mel2wav.ms / meta.json 的目录。",
        "补 `vits/` 三件套",
    ),
    "E3007": (
        "这张卡没有自带语音模型（v2 起语音是必需项）。"
        "manifest.contents.voice.dir 必须指向含 text2dur.ms / mel2wav.ms / meta.json 的目录"
        "（当前 voice.dir 为空）。",
        "补 `vits/` 三件套",
    ),
    "E3008": (
        "语音模型目录不存在：{dir}",
        "检查 `voice.dir`",
    ),
    "E3009": (
        "缺少语音模型：{path}",
        "补齐 `text2dur.ms`/`mel2wav.ms`/`meta.json`",
    ),
    "E3010": (
        "语音模型元信息不是合法 JSON：{detail}",
        "重新生成 meta.json",
    ),
    "E3011": (
        "语音 meta.json 缺少字段：{field}",
        "按 §3.4 补齐",
    ),
    "E3012": (
        "缺少人格文件：{persona}",
        "补 `persona.txt`",
    ),
    "E3013": (
        "缺少台词库：{lines}",
        "补 `lines.json`",
    ),
    "E3014": (
        "contents.persona 和 contents.lines 必须是相对路径字符串",
        "改成字符串路径",
    ),
    "E3015": (
        "外观入口必须是 .model3.json：{entry}",
        "改 entry 或补 model3",
    ),
    # --- E4xxx Live2D ---
    "E4001": (
        "外观入口不是合法 JSON：{entry}：{detail}",
        "检查 model3.json",
    ),
    "E4002": (
        "外观入口缺少 FileReferences：{entry}",
        "用 Live2D 工具重新导出",
    ),
    "E4003": (
        "Live2D 缺 Moc 文件：{path}（由 {entry} 的 FileReferences.Moc 引用）",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4004": (
        "Live2D 缺贴图：{path}",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4005": (
        "Live2D 缺 {key} 文件：{path}",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4006": (
        "Live2D 缺表情文件：{path}",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4007": (
        "Live2D 缺动作文件：{path}",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4008": (
        "Live2D 缺动作音效：{path}",
        "按提示补齐对应文件，保持相对路径",
    ),
    "E4009": (
        "Live2D 资源是 0 字节：{path}",
        "重新导出/重新复制",
    ),
    "E4010": (
        "model3.json 引用必须是相对路径：{ref}",
        "改成相对路径，不要 `..`/反斜杠/URL",
    ),
    "E4011": (
        "model3.json 引用含 .. 或反斜杠：{ref}",
        "改成相对路径，不要 `..`/反斜杠/URL",
    ),
    "E4012": (
        "model3.json 引用与包内路径大小写不一致：{ref} → 实际是 {actual}",
        "改成与文件完全一致的大小写",
    ),
    # --- E5xxx 语音模型语义 ---
    "E5001": (
        "语音模型是 0 字节：{path}",
        "重新转换/复制 `.ms`",
    ),
    "E5002": (
        "语音 meta.json 的 symbols 不是非空数组",
        "重新生成 meta.json",
    ),
    "E5003": (
        "语音 meta.json 的 sample_rate 必须是正整数（当前 {value}）",
        "修正 meta.json",
    ),
    "E5004": (
        "语音 meta.json 的 {field} 不是非空字符串",
        "补 `model_text2dur`/`model_mel2wav`",
    ),
    "E5005": (
        "台词库不是合法 JSON 或缺少 lines 数组：{path}",
        "修正 lines.json",
    ),
    "E5006": (
        "台词库第 {index} 条缺少 text 或 key",
        "补齐字段",
    ),
    # --- E6xxx 清单路径安全 ---
    "E6001": (
        "清单里的路径使用了反斜杠：{path}（必须用 `/`）",
        "按提示改路径",
    ),
    "E6002": (
        "清单路径必须是相对卡根目录的路径：{path}",
        "按提示改路径",
    ),
    "E6003": (
        "清单路径含 ..，存在路径穿越风险：{path}",
        "按提示改路径",
    ),
    "E6004": (
        "清单路径为空或指向目录：{field}",
        "按提示改路径",
    ),
    "E6005": (
        "清单路径含非法字符：{path}",
        "按提示改路径",
    ),
    "E6006": (
        "清单路径大小写与包内不一致：{path} → 实际是 {actual}",
        "按提示改路径",
    ),
}

# ---------------------------------------------------------------------------
# 警告（SPEC §6.2，25 条）
# ---------------------------------------------------------------------------

_WARNING_MESSAGES = {
    "W1001": (
        "解压后约 {mb} MB，超过建议上限 500 MB，手机上导入/加载可能很慢",
        "精简素材或拆分外观",
    ),
    "W1002": (
        "压缩包有 {count} 个文件，超过建议上限 2000 个",
        "合并/精简贴图与动作文件",
    ),
    "W1003": (
        "条目名含非 ASCII 字符：{name}（未在真机验证，建议改成英文）",
        "把条目名改成 ASCII",
    ),
    "W1004": (
        "压缩包含目录条目：{name}（不是错误，但建议不写目录条目）",
        "打包时不要写目录条目",
    ),
    "W1005": (
        "压缩包含系统垃圾文件：{name}，建议删除",
        "删除 .DS_Store/__MACOSX/Thumbs.db 后重打",
    ),
    "W1006": (
        "manifest.json 在子目录 {path}；App 能导入，但不符合本契约，建议重打包到根目录",
        "把文件移到压缩包根目录",
    ),
    "W2001": (
        "卡名超过 40 字符，部分界面会被截断",
        "缩短 `name`",
    ),
    "W2002": (
        "createdAt 不是 ISO 8601 UTC 格式（仅展示用，不影响导入）",
        "写成 `2026-11-27T13:00:23Z`",
    ),
    "W2003": (
        "当前 App 不校验 checks（size/sha256），该字段不会生效",
        "删除 `checks`",
    ),
    "W2004": (
        "当前 App 不读取 minAppVersion，该字段不会生效",
        "删除 `minAppVersion`",
    ),
    "W2005": (
        "清单含未知字段 {key}，将被忽略",
        "删除未知字段",
    ),
    "W3001": (
        "这张卡没有自带外观，导入后会沿用宿主/内置外观",
        "补 `live2d/` 外观目录",
    ),
    "W3002": (
        "persona 路径是 {path}，但运行时只读根目录 persona.txt，人格不会生效",
        "把 `persona.txt` 放到根目录",
    ),
    "W3003": (
        "台词库声明为 {path}，运行时只读 {runtime}，台词可能不生效",
        "把 `lines` 改成 `<voice.dir>/lines.json` 并补一份镜像",
    ),
    "W3004": (
        "缺少运行时实际读取的台词库：{path}（当前 App 会静默使用空台词）",
        "把 `lines.json` 复制一份到 `<voice.dir>/lines.json`",
    ),
    "W3005": (
        "两份台词库内容不一致：根 lines.json 与 {path}",
        "保持两份逐字节一致",
    ),
    "W3006": (
        "manifest 的 sampleRate={declared} 与 meta.json 的 {actual} 不一致"
        "（以 meta 为准，打包器将写 {actual}）",
        "由打包器写入 meta 真值",
    ),
    "W3007": (
        "语音 G2P 数据缺失：{path}（发音质量会下降，但不会报错）",
        "从模型目录补齐 `tts/` 下的两个 json",
    ),
    "W3008": (
        "语音 symbols 的第 0 个不是 `_`，blank 音素会映射错",
        "沿用训练时的 symbols，保持首项为 `_`",
    ),
    "W3009": (
        "语音 meta.json 没有 speakers，将默认用说话人 0",
        "补 `speakers` 数组",
    ),
    "W4001": (
        "外观 model3.json 的 Version 不是 3（Cubism 3/4 格式），当前样本均为 3",
        "用 Live2D Cubism 3/4 重新导出",
    ),
    "W4002": (
        "moc3 文件头不是 MOC3，可能不是有效的 Live2D 模型",
        "重新导出 moc3",
    ),
    "W5001": (
        "采样率 {n} 不在实测白名单内（仅 22050 经过真机验证）",
        "使用 22050",
    ),
    "W5002": (
        "台词库某条的 ids 与 w_ceil 长度不一致（当前运行时不使用这两个字段）",
        "重新生成 lines.json",
    ),
    "W5003": (
        "台词库某条的 ids 超出 symbols 范围（当前运行时不使用）",
        "重新生成 lines.json",
    ),
}

# ---------------------------------------------------------------------------
# 提示（SPEC §6.3，12 条）
# ---------------------------------------------------------------------------

_INFO_MESSAGES = {
    "I1001": (
        "使用 store 模式（适合 .ms/贴图，省 CPU）",
        "",
    ),
    "I1002": (
        "manifest.json 不在压缩包第一个条目（App 不关心，无影响）",
        "",
    ),
    "I1003": (
        "压缩包含归档注释，App 忽略",
        "",
    ),
    "I2001": (
        "已存在 id 为 {id} 的卡，导入后会落成 {id}_1",
        "换一个 id",
    ),
    "I2002": (
        "清单含未知内容块 {key}，将被忽略",
        "删除未知内容块",
    ),
    "I2003": (
        "检测到 v1 卡，已按 v2 规则归一化（重打包将升级为 v2）",
        "",
    ),
    "I3001": (
        "这张卡没有自带人格，导入后沿用当前人格",
        "补 `persona.txt`",
    ),
    "I3002": (
        "这张卡没有预置台词，轻点/长按将使用空台词库",
        "补 `lines.json`",
    ),
    "I4001": (
        "包内含 Live2D 未引用文件（如 xklive.json / cc_*.cfg），不影响导入",
        "可删除未引用文件减小体积",
    ),
    "I4002": (
        "外观贴图数量较多（{count} 张），低端机显存压力大",
        "合并贴图或降低分辨率",
    ),
    "I5001": (
        "语音模型只校验存在性/大小，未校验是否为有效 MS Lite 模型",
        "",
    ),
    "I5002": (
        "当前采样率为 {n}；22050 是当前唯一真机实测的采样率",
        "",
    ),
}

# ---------------------------------------------------------------------------
# 卡 v3 校验（PACKER_HANDOFF §11 / §12.2；CardStudio 2.0 追加）
#
# 只追加不改旧码：E8001–E8006 结构/路径/自证，W8001–W8002 贴图预算，I8001 绑定提示。
# ---------------------------------------------------------------------------

_V3_ERROR_MESSAGES = {
    "E8001": (
        "contents.anim.type 不能是 live2d：live2d 模型请由用户单独导入，卡片不再内嵌",
        "从卡里移除 Live2D 模型；改用 live2dHint 让 App 绑定用户自备的模型",
    ),
    "E8002": (
        "contents.anim.type 不合法：{type}（只允许 pmx / gltf / image）",
        "把 contents.anim.type 改成 pmx / gltf / image",
    ),
    "E8003": (
        "contents.anim.model 指向的文件在卡里不存在：{model}",
        "确认文件在卡内路径与 manifest 一致（大小写敏感，反斜杠改 `/`）；用 CardStudio 2.0+ 重新打包",
    ),
    "E8004": (
        "v3 卡缺少 report.json（打包自证文件）",
        "用 CardStudio 2.0+ 重新打包；v3 卡必须带 report.json",
    ),
    "E8005": (
        "report.json 不是合法 JSON 或缺关键字段：{detail}",
        "用 CardStudio 2.0+ 重新打包生成 report.json"
        "（字段：version/source/counts/textures/coverage/warnings/errors）",
    ),
    "E8006": (
        "contents.anim.{field} 声明的文件在卡里不存在：{path}",
        "补齐缺失的烘焙/动作文件，或用 CardStudio 2.0+ 重新打包",
    ),
}

_V3_WARNING_MESSAGES = {
    "W8001": (
        "report.json 的 textures.bytesDecoded = {mb} MB，超过 128 MB 贴图预算"
        "（运行时会被迫降采样，低端机可能丢贴图）",
        "把贴图最长边缩到 2048 以内（推荐 1024）后重新打包",
    ),
    "W8002": (
        "贴图最长边超过 2048：{path}（{w}×{h}），WebGL 可能传不上去（材质变黑）",
        "把贴图缩到最长边 ≤ 2048（推荐 ≤ 1024）后重新打包",
    ),
}

_V3_INFO_MESSAGES = {
    "I8001": (
        "v3 卡没有 live2dHint（纯语音 / 3D 卡，App 不会提示绑定 Live2D）",
        "需要绑定 Live2D 时用 `pack --hint-from <Live2D 模型目录>` 重新打包",
    ),
}


# ---------------------------------------------------------------------------
# 角色语言校验（CardStudio 2.2 追加；CARDSTUDIO_REQUEST_v2.2 §1）
#
# E8101 语音语言 ≠ 人设/台词语言；E8103 manifest.language 与 vits meta 冲突；
# E8104 manifest.language 非法；W8102 meta 读不到 / 符号表无法识别（标 other 放行）。
# ---------------------------------------------------------------------------

_LANGUAGE_ERROR_MESSAGES = {
    "E8101": (
        "角色语言不一致：{detail}（vits/meta.json 符号表判定的语音语言必须与"
        " persona.txt / lines.json 一致）",
        "把语音模型换成与人格/台词同语言的模型，或把人格与台词改成与语音一致的语言后重新打包",
    ),
    "E8103": (
        "manifest.language 与 vits/meta.json 冲突：manifest.language={declared}，voice={voice}",
        "去掉 manifest.language（或 --language）让打包器按 vits/meta.json 自动推断，"
        "或改成与 voice 相同的语言",
    ),
    "E8104": (
        "manifest.language 值非法：{value}（只允许 ja / zh / other）",
        "把 manifest.language 改成 ja / zh / other",
    ),
}

_LANGUAGE_WARNING_MESSAGES = {
    "W8102": (
        "无法从语音 meta.json 判定语言（{detail}），已标为 other（允许出卡）",
        "检查 vits/meta.json 的 symbols 是否为正常的日文 Open JTalk 音素集或中文拼音音素集；"
        "也可用 `pack --language ja|zh|other` 显式声明",
    ),
}

_LANGUAGE_INFO_MESSAGES = {}


# ---------------------------------------------------------------------------
# 打包 / 写盘阶段（E7xxx，SPEC §6 之外的运行时错误组）
#
# 这 5 个码不参与「96 条校验规则」：它们只由 pack() 产出，不出现在 validate()
# 的规则列表里。CLI 一律映射为退出码 3（IO 错误）。
# ---------------------------------------------------------------------------

_PACK_MESSAGES = {
    "E7001": (
        "写盘失败：{path}（磁盘空间不足 / 无权限 / 文件被占用）",
        "检查磁盘剩余空间与输出目录权限；关闭占用该文件的程序后重试",
    ),
    "E7002": (
        "源文件名含非 ASCII 字符：{name}（v2 Live2D 卡的压缩包条目名必须是 ASCII）",
        "v2 Live2D 卡把该文件/目录改成英文或数字后重试：Live2D 的 model3.json 按文件名"
        "引用贴图/动作，改名必须递归重写引用；本版不做自动改名，宁可明确报错，也不静默"
        "产出外观坏掉的卡。v3 卡（contents.anim.type 为 pmx/gltf/image）允许中文条目名，"
        "PMX/glTF 内按原始引用逐字节写入即可，不需要改名。",
    ),
    "E7003": (
        "单文件或总解压体积超过 4 GB（本格式不使用 zip64）",
        "精简素材或拆分内容；本格式上限 4 GB，不支持 zip64",
    ),
    "E7004": (
        "输出路径非法：{path}（与源目录重叠 / 指向目录 / 与源文件相同）",
        "换一个输出目录/文件名；不要写进源素材目录，也不要覆盖输入卡",
    ),
    "E7005": (
        "写盘时发生未预期的 IO 异常：{detail}",
        "查看诊断日志与磁盘状态后重试；持续失败请反馈",
    ),
}


def _build_table():
    table = {}
    for level, mapping in (
        (LEVEL_ERROR, _ERROR_MESSAGES),
        (LEVEL_WARNING, _WARNING_MESSAGES),
        (LEVEL_INFO, _INFO_MESSAGES),
        (LEVEL_ERROR, _V3_ERROR_MESSAGES),
        (LEVEL_WARNING, _V3_WARNING_MESSAGES),
        (LEVEL_INFO, _V3_INFO_MESSAGES),
        (LEVEL_ERROR, _LANGUAGE_ERROR_MESSAGES),
        (LEVEL_WARNING, _LANGUAGE_WARNING_MESSAGES),
        (LEVEL_INFO, _LANGUAGE_INFO_MESSAGES),
        (LEVEL_ERROR, _PACK_MESSAGES),
    ):
        for code, (message, hint) in mapping.items():
            table[code] = ErrorDef(code=code, level=level, message=message, hint=hint)
    return table


#: 全部码（旧 96 + v3 追加 9 + 语言 4 + 5 条打包码），``code -> ErrorDef``
ERRORS = _build_table()

#: 按码段排序的全部码
ALL_CODES = tuple(sorted(ERRORS))
#: 旧 SPEC §6 的 96 条校验码（稳定，不得增减）
LEGACY_SPEC_CODES = tuple(
    sorted(_ERROR_MESSAGES) + sorted(_WARNING_MESSAGES) + sorted(_INFO_MESSAGES)
)
#: v3 追加的 9 条校验码
V3_CODES = tuple(
    sorted(_V3_ERROR_MESSAGES) + sorted(_V3_WARNING_MESSAGES) + sorted(_V3_INFO_MESSAGES)
)
#: CardStudio 2.2 角色语言校验追加的 4 条（E8101 / E8103 / E8104 / W8102）
LANGUAGE_CODES = tuple(
    sorted(_LANGUAGE_ERROR_MESSAGES)
    + sorted(_LANGUAGE_WARNING_MESSAGES)
    + sorted(_LANGUAGE_INFO_MESSAGES)
)
#: validate() 会产出的全部校验码（旧 96 + v3 9 + 语言 4）
SPEC_CODES = tuple(sorted(LEGACY_SPEC_CODES + V3_CODES + LANGUAGE_CODES))
ERROR_CODES = tuple(
    sorted(_ERROR_MESSAGES) + sorted(_V3_ERROR_MESSAGES) + sorted(_LANGUAGE_ERROR_MESSAGES)
)
WARNING_CODES = tuple(
    sorted(_WARNING_MESSAGES) + sorted(_V3_WARNING_MESSAGES) + sorted(_LANGUAGE_WARNING_MESSAGES)
)
INFO_CODES = tuple(
    sorted(_INFO_MESSAGES) + sorted(_V3_INFO_MESSAGES) + sorted(_LANGUAGE_INFO_MESSAGES)
)
#: 打包阶段错误（E7xxx）
PACK_CODES = tuple(sorted(_PACK_MESSAGES))
#: 任何 E 段错误码（validate 用来判定 ok/importable）
ANY_ERROR_CODES = tuple(code for code, d in ERRORS.items() if d.level == LEVEL_ERROR)


class _MissingField(dict):
    """格式化时把未知占位符原样留下，绝不因缺字段抛异常。"""

    def __missing__(self, key):
        return "{" + key + "}"


def issue(code, path="", **fields):
    """构造一条 ``ValidationIssue``（SPEC §6.0 的五个固定字段）。

    :param code: 96 个码之一，未知码属于编程错误，直接 ``KeyError``。
    :param path: 相关包内路径；没有则为 ``""``。文案里的 ``{path}`` 占位符
        会自动取这个值（所以规则不需要重复传 ``path=``）。
    :param fields: 其它文案占位符，例如 ``detail`` / ``entry`` / ``ref``。
    """
    definition = ERRORS[code]
    format_fields = dict(fields)
    format_fields.setdefault("path", path or "")
    try:
        message = definition.message.format_map(_MissingField(format_fields))
    except (ValueError, IndexError):  # 文案里的花括号写坏了：退回原始模板
        message = definition.message
    return {
        "code": code,
        "level": definition.level,
        "path": path or "",
        "message": message,
        "hint": definition.hint,
    }


def level_of(code):
    """返回码的级别；未知码返回 ``""``。"""
    definition = ERRORS.get(code)
    return definition.level if definition else ""


def default_message(code):
    """返回码的默认文案模板（未格式化）。"""
    return ERRORS[code].message


def verify_table():
    """自检码表：旧 59/25/12 + v3 6/2/1 + 语言 3/1/0、打包码 5 条、码段与级别一致。

    返回 ``None``；发现问题抛 ``AssertionError``（这是实现自检，不是用户输入）。
    """
    assert len(_ERROR_MESSAGES) == 59, "旧 error 码应为 59 条，实际 %d" % len(_ERROR_MESSAGES)
    assert len(_WARNING_MESSAGES) == 25, "旧 warning 码应为 25 条，实际 %d" % len(_WARNING_MESSAGES)
    assert len(_INFO_MESSAGES) == 12, "旧 info 码应为 12 条，实际 %d" % len(_INFO_MESSAGES)
    assert len(LEGACY_SPEC_CODES) == 96, "旧总码数应为 96，实际 %d" % len(LEGACY_SPEC_CODES)
    assert len(_V3_ERROR_MESSAGES) == 6, "v3 error 码应为 6 条，实际 %d" % len(_V3_ERROR_MESSAGES)
    assert len(_V3_WARNING_MESSAGES) == 2, "v3 warning 码应为 2 条，实际 %d" % len(_V3_WARNING_MESSAGES)
    assert len(_V3_INFO_MESSAGES) == 1, "v3 info 码应为 1 条，实际 %d" % len(_V3_INFO_MESSAGES)
    assert len(V3_CODES) == 9, "v3 总码数应为 9，实际 %d" % len(V3_CODES)
    assert len(_LANGUAGE_ERROR_MESSAGES) == 3, (
        "语言 error 码应为 3 条，实际 %d" % len(_LANGUAGE_ERROR_MESSAGES)
    )
    assert len(_LANGUAGE_WARNING_MESSAGES) == 1, (
        "语言 warning 码应为 1 条，实际 %d" % len(_LANGUAGE_WARNING_MESSAGES)
    )
    assert len(_LANGUAGE_INFO_MESSAGES) == 0, (
        "语言 info 码应为 0 条，实际 %d" % len(_LANGUAGE_INFO_MESSAGES)
    )
    assert len(LANGUAGE_CODES) == 4, "语言总码数应为 4，实际 %d" % len(LANGUAGE_CODES)
    assert len(ERROR_CODES) == 68, "error 码应为 68 条，实际 %d" % len(ERROR_CODES)
    assert len(WARNING_CODES) == 28, "warning 码应为 28 条，实际 %d" % len(WARNING_CODES)
    assert len(INFO_CODES) == 13, "info 码应为 13 条，实际 %d" % len(INFO_CODES)
    assert len(SPEC_CODES) == 109, "总码数应为 109，实际 %d" % len(SPEC_CODES)
    assert len(PACK_CODES) == 5, "打包码应为 5 条，实际 %d" % len(PACK_CODES)
    assert len(ALL_CODES) == 114, "全部码应为 114 条，实际 %d" % len(ALL_CODES)
    assert not (set(LEGACY_SPEC_CODES) & set(V3_CODES)), "旧码与 v3 码不得重叠"
    assert not (set(LEGACY_SPEC_CODES) & set(LANGUAGE_CODES)), "旧码与语言码不得重叠"
    assert not (set(V3_CODES) & set(LANGUAGE_CODES)), "v3 码与语言码不得重叠"
    for code, definition in ERRORS.items():
        expected = {
            "E": LEVEL_ERROR,
            "W": LEVEL_WARNING,
            "I": LEVEL_INFO,
        }[code[0]]
        assert definition.level == expected, "%s 的级别应为 %s" % (code, expected)
        assert definition.message, "%s 缺少默认文案" % code
        # 用空参数试格式化：缺字段时不会抛异常，只会留下占位符
        definition.message.format_map(_MissingField())
