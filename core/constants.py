# -*- coding: utf-8 -*-
"""CardStudio 核心引擎契约常量。

本模块只放常量与纯数据，不放业务逻辑。
所有取值逐条抄自 ``SPEC.md`` 附录 A「契约常量」，并在注释里标注对应章节；
SPEC 未列入但实现必需的派生常量统一放在文件后半段，并注明「派生」。
"""

# ---------------------------------------------------------------------------
# 版本（SPEC §2.1、§2.3、§7.1）
# ---------------------------------------------------------------------------

#: 支持读入的 manifest 版本（v1 旧格式 / v2 avatar / v3 卡，PACKER_HANDOFF §12.2）
SUPPORTED_FORMAT_VERSIONS = (1, 2, 3)
#: 打包器默认输出形态（v3；PACKER_ALIGN_v3 D1/D4）
WRITE_FORMAT_VERSION = 3
#: 仍可写入的 v2 形态：GUI 本轮不改，Live2D 卡继续走 v2；``--format 2`` 可强制回退
V2_FORMAT_VERSION = 2
#: ``--format`` 可选的强制写入版本
WRITABLE_FORMAT_VERSIONS = (2, 3)
#: ``--format`` 的 auto 取值（按素材内容自动选 v2 / v3）
FORMAT_AUTO = "auto"
#: ``format`` 字段唯一合法值
FORMAT_VALUE = "lcard"

# ---------------------------------------------------------------------------
# id（SPEC §2.2、附录 A）
# ---------------------------------------------------------------------------

ID_PATTERN = r"^[a-z0-9_-]{1,32}$"
ID_MAX_LENGTH = 32
#: 保留名：builtin 是运行时哨兵值，_import 是导入临时目录名
RESERVED_IDS = ("builtin", "_import")

# ---------------------------------------------------------------------------
# 外观（SPEC §2.4、附录 A）
# ---------------------------------------------------------------------------

AVATAR_TYPES_KNOWN = ("live2d", "vrm", "gltf", "spine")
AVATAR_TYPES_SUPPORTED = ("live2d",)
#: type 缺失或空串时按 live2d 处理（CM:1504-1505）
AVATAR_TYPE_DEFAULT = "live2d"
VIEW_HINTS = ("bust", "full", "auto")
#: 读取时非法/缺失的 viewHint 一律按 auto（CM:1475-1480）
VIEW_HINT_DEFAULT = "auto"
#: 打包器写 v2 时必须显式写 bust 或 full，不写 auto（SPEC §2.4、D5）
VIEW_HINT_WRITE_DEFAULT = "bust"
#: 入口文件后缀（SPEC §4.5 第 1 条）
MODEL3_SUFFIX = ".model3.json"
#: Live2D Cubism 3/4 的 model3 Version（SPEC §4.4、W4001）
MODEL3_REQUIRED_VERSION = 3
#: moc3 文件头魔数（W4002）
MOC3_MAGIC = b"MOC3"

# ---------------------------------------------------------------------------
# 语音（SPEC §2.5、§3、附录 A）
# ---------------------------------------------------------------------------

#: 语音目录固定名（SPEC §3.9、§5.3 L5）
VOICE_DIR_DEFAULT = "vits"
#: 语音三件套（CM:1622-1630 硬编码）
VOICE_REQUIRED_FILES = ("text2dur.ms", "mel2wav.ms", "meta.json")
#: 运行时实际读取的台词库文件名（IX:1470）
VOICE_LINES_FILE = "lines.json"
#: 语速 meta 文件名
VOICE_META_FILE = "meta.json"
#: meta.json 的模型路径字段（相对 meta.json 所在目录）
META_MODEL_TEXT2DUR = "model_text2dur"
META_MODEL_MEL2WAV = "model_mel2wav"
#: meta.json 的 G2P 数据路径字段
META_ACCENT_DICT = "accent_dict"
META_KANA_TABLE = "kana_table"
#: E3011 覆盖的必需字段；缺失即报错
META_REQUIRED_FIELDS = ("sample_rate", "symbols", META_MODEL_TEXT2DUR, META_MODEL_MEL2WAV)
#: G2P 数据缺失时的约定回退路径（相对语音目录），用于 W3007
G2P_DEFAULT_FILES = {
    META_ACCENT_DICT: "tts/accent_dict.json",
    META_KANA_TABLE: "tts/kana_phoneme.json",
}

SAMPLE_RATE_WHITELIST = (22050, 24000, 44100, 48000)
SAMPLE_RATE_TESTED = (22050,)

# ---------------------------------------------------------------------------
# 运行时布局（SPEC §5.2、§5.3）
# ---------------------------------------------------------------------------

#: 人格文件必须在卡根，文件名固定（CM:1460 硬编码）
PERSONA_FILE = "persona.txt"
#: 压缩包根清单
MANIFEST_PATH = "manifest.json"
#: 旧格式清单（只出现在错误文案里，不作为定位依据）
LEGACY_MANIFEST_PATH = "card.json"

# ---------------------------------------------------------------------------
# 体积与数量建议值（SPEC §1.6、附录 A）
# ---------------------------------------------------------------------------

LIMITS = {
    "warn_uncompressed_bytes": 524288000,
    "warn_file_count": 2000,
}

# ---------------------------------------------------------------------------
# zip 写入参数（SPEC §1.3、§1.4、§1.5、附录 A）
# ---------------------------------------------------------------------------

ZIP_METHOD_DEFLATE = 8
ZIP_METHOD_STORE = 0
ZIP_ALLOWED_METHODS = (ZIP_METHOD_STORE, ZIP_METHOD_DEFLATE)
ZIP_ALLOW_ZIP64 = False
#: 条目名编码：v2 Live2D 卡仍要求纯 ASCII（model3.json 按文件名引用贴图/动作，
#: 改名必须递归重写引用）；v3 卡（anim.type 为 pmx/gltf/image）按
#: PACKER_HANDOFF §1「允许中文名」走 UTF-8，见下面的 ZIP_NAME_CHARSET_V3。
ZIP_NAME_CHARSET = "ascii"
#: v3 卡（contents.anim.type 为 pmx/gltf/image）的条目名编码（HANDOFF §1）
ZIP_NAME_CHARSET_V3 = "utf-8"
ZIP_FORWARD_SLASH_ONLY = True
ZIP_DIRECTORY_ENTRIES = False
ZIP_COMPRESS_LEVEL = 6
#: 固定时间戳，保证同输入产物可复现（样本时间戳各异，App 不读）
ZIP_FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)
#: 文件权限位 0644
ZIP_FILE_MODE = 0o644
#: 已压缩数据允许 store（SPEC §1.4）
ZIP_STORE_EXTENSIONS = (".ms", ".png")

# ---------------------------------------------------------------------------
# manifest 键集合（SPEC §2.1、§2.4、§2.5、§2.6）
# ---------------------------------------------------------------------------

MANIFEST_KNOWN_KEYS = (
    "format",
    "version",
    "id",
    "name",
    "subtitle",
    "author",
    "createdAt",
    # CardStudio 2.2：角色语言声明（ja / zh / other，v3 卡由打包器按 vits meta 推出）
    "language",
    "contents",
    # 以下两个键 App 未实现，但 SPEC 单列了 W2003/W2004，故不算「未知字段」
    "checks",
    "minAppVersion",
)
CONTENTS_KNOWN_KEYS = (
    "avatar",
    "live2d",
    "voice",
    "vits",
    "persona",
    "lines",
    # v3（PACKER_HANDOFF §12.2）
    "anim",
    "live2dHint",
)

# ---------------------------------------------------------------------------
# 卡 v3（PACKER_HANDOFF §1 / §2 / §7 / §11 / §12.2）
# ---------------------------------------------------------------------------

#: 允许的动画类型；``live2d`` 被明确禁止（E8001：Live2D 模型由用户单独导入）
ANIM_TYPES = ("pmx", "gltf", "image")
ANIM_TYPE_LIVE2D = "live2d"
#: 打包器把 PMX 及其贴图放进卡内的固定目录（§1）
PMX_SUFFIX = ".pmx"
GLTF_SUFFIXES = (".gltf", ".glb")
PMX_DIR = "pmx"
PMX_MOTION_DIR = "motion"
#: ``contents.anim`` 里的路径字段（model 由 E8003 负责，其余由 E8006 负责）
ANIM_PATH_FIELDS = ("model", "motion", "idle", "rig", "expressions", "materials", "idleBaked")
ANIM_AUX_PATH_FIELDS = ("motion", "idle", "rig", "expressions", "materials", "idleBaked")
ANIM_KNOWN_KEYS = (
    "type",
    "model",
    "motion",
    "idle",
    "rig",
    "expressions",
    "materials",
    "idleBaked",
    "expressionsMap",
    "hide",
)

#: 打包器生成并写进卡根目录的四个烘焙文件（§3–§6）
RIG_FILE = "rig.json"
EXPRESSIONS_FILE = "expressions.json"
MATERIALS_FILE = "materials.json"
IDLE_FILE = "idle.json"
#: 四个烘焙文件：(``pmxkit.analyze()`` 的键, ``manifest.contents.anim`` 的字段名, 卡内文件名)
BAKE_FILES = (
    ("rig", "rig", RIG_FILE),
    ("expressions", "expressions", EXPRESSIONS_FILE),
    ("materials", "materials", MATERIALS_FILE),
    ("idle", "idleBaked", IDLE_FILE),
)
#: 卡生成物：打包时重新生成，源目录里同名的旧文件不直接复制
GENERATED_CARD_FILES = (
    "manifest.json",
    "report.json",
    RIG_FILE,
    EXPRESSIONS_FILE,
    MATERIALS_FILE,
    IDLE_FILE,
)

#: v3 必需文件：打包自证（§7）
REPORT_FILE = "report.json"
REPORT_VERSION = 1
#: E8005 检查的 7 个关键字段
REPORT_REQUIRED_KEYS = (
    "version",
    "source",
    "counts",
    "textures",
    "coverage",
    "warnings",
    "errors",
)
#: 必须是 JSON 对象的子块 / 必须是数组的子块
REPORT_DICT_KEYS = ("source", "counts", "textures", "coverage")
REPORT_LIST_KEYS = ("warnings", "errors")
#: 可选附加字段：是否存在 SDEF 权重顶点（HANDOFF §9「保留原数据，标 sdef:true」）
#: 不是必需字段（旧 report.json 没有也算合法，按 false 处理）
REPORT_SDEF_KEY = "sdef"
#: 打包器补齐的最小形状（pmxkit 缺失 / 缺子字段时兜底）
REPORT_COUNT_KEYS = (
    "vertices",
    "triangles",
    "materials",
    "bones",
    "morphs",
    "rigidBodies",
    "joints",
)
REPORT_TEXTURE_KEYS = (
    "used",
    "loaded",
    "missing",
    "converted",
    "bytesBefore",
    "bytesAfter",
    "bytesDecoded",
    "oversize",
)
REPORT_TEXTURE_LIST_KEYS = ("missing", "oversize")
REPORT_COVERAGE_KEYS = ("keyBones", "blink", "mouth", "blush")

#: 贴图预算（§11.1 单张最长边 / §11.2 解码后总量）
TEXTURE_BUDGET_BYTES = 128 * 1024 * 1024
TEXTURE_MAX_SIDE = 2048
#: W8002 扫描（纯标准库读文件头）的图片后缀
TEXTURE_IMAGE_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".tga",
    ".bmp",
    ".gif",
    ".webp",
    ".dds",
)

#: 关键骨语义（取自自研引擎 mmd-standard.js 的 KEY_SEMANTICS，覆盖率闸门只认这 6 个）
KEY_BONE_SEMANTICS = ("center", "upperBody", "neck", "head", "arm.L", "arm.R")

#: live2dHint 元信息（§12.2；params/paramSource 是 live2dkit 的可选扩展，用于 Jaccard 指纹）
LIVE2D_HINT_KEYS = (
    "names",
    "motionGroups",
    "paramSig",
    "textureCount",
    "preferredModelId",
    "params",
    "paramSource",
)

#: 建议卡名长度上限（W2001）
NAME_MAX_RECOMMENDED = 40
#: 建议贴图数量上限（I4002）
TEXTURE_MAX_RECOMMENDED = 8

#: createdAt 的合法性（W2002）
CREATED_AT_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"

#: 系统垃圾文件（W1005、打包时跳过）
JUNK_FILE_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini")
JUNK_DIR_PREFIXES = ("__MACOSX/",)

# ---------------------------------------------------------------------------
# 清单路径非法字符（E6005）
# ---------------------------------------------------------------------------

#: SPEC §6.1 E6005：含 < > : " | ? * 或控制字符
ILLEGAL_PATH_CHARS_PATTERN = r'[<>:"|?*\x00-\x1f]'
#: SPEC §6.1 E1007 / E6002：盘符
DRIVE_PREFIX_PATTERN = r"^[A-Za-z]:"
#: SPEC §6.1 E4010：URL / data: 等 scheme
URL_SCHEME_PATTERN = r"^[A-Za-z][A-Za-z0-9+.\-]*:"

# ---------------------------------------------------------------------------
# 错误码统计（同一码不得改号或改语义，SPEC §9.1）
#
# 旧 101 码（96 条 SPEC 校验码 + 5 条 E7xxx 打包码）原样保留；
# v3 追加 9 条（E8001–E8006 / W8001–W8002 / I8001）。
# CardStudio 2.2 角色语言校验再追加 4 条（E8101 / E8103 / E8104 / W8102）。
# ---------------------------------------------------------------------------

#: 旧 96 条校验码（59 error / 25 warning / 12 info）—— 不得变动
LEGACY_ERROR_COUNT = 59
LEGACY_WARNING_COUNT = 25
LEGACY_INFO_COUNT = 12
LEGACY_TOTAL_RULE_COUNT = 96
#: v3 追加码（E8001–E8006 / W8001–W8002 / I8001）
V3_ERROR_COUNT = 6
V3_WARNING_COUNT = 2
V3_INFO_COUNT = 1
V3_TOTAL_RULE_COUNT = 9
#: CardStudio 2.2 角色语言校验码（E8101 / E8103 / E8104 / W8102）
LANGUAGE_ERROR_COUNT = 3
LANGUAGE_WARNING_COUNT = 1
LANGUAGE_INFO_COUNT = 0
LANGUAGE_TOTAL_RULE_COUNT = 4
#: 当前全部校验码（旧 96 + v3 追加 9 + 语言 4）
EXPECTED_ERROR_COUNT = LEGACY_ERROR_COUNT + V3_ERROR_COUNT + LANGUAGE_ERROR_COUNT
EXPECTED_WARNING_COUNT = LEGACY_WARNING_COUNT + V3_WARNING_COUNT + LANGUAGE_WARNING_COUNT
EXPECTED_INFO_COUNT = LEGACY_INFO_COUNT + V3_INFO_COUNT + LANGUAGE_INFO_COUNT
EXPECTED_TOTAL_RULE_COUNT = (
    LEGACY_TOTAL_RULE_COUNT + V3_TOTAL_RULE_COUNT + LANGUAGE_TOTAL_RULE_COUNT
)
