# -*- coding: utf-8 -*-
"""CardStudio 核心引擎契约常量。

本模块只放常量与纯数据，不放业务逻辑。
所有取值逐条抄自 ``SPEC.md`` 附录 A「契约常量」，并在注释里标注对应章节；
SPEC 未列入但实现必需的派生常量统一放在文件后半段，并注明「派生」。
"""

# ---------------------------------------------------------------------------
# 版本（SPEC §2.1、§2.3、§7.1）
# ---------------------------------------------------------------------------

#: 支持读入的 manifest 版本
SUPPORTED_FORMAT_VERSIONS = (1, 2)
#: 打包器唯一输出形态
WRITE_FORMAT_VERSION = 2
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
ZIP_NAME_CHARSET = "ascii"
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
    "contents",
    # 以下两个键 App 未实现，但 SPEC 单列了 W2003/W2004，故不算「未知字段」
    "checks",
    "minAppVersion",
)
CONTENTS_KNOWN_KEYS = ("avatar", "live2d", "voice", "vits", "persona", "lines")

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
# ---------------------------------------------------------------------------

EXPECTED_ERROR_COUNT = 59
EXPECTED_WARNING_COUNT = 25
EXPECTED_INFO_COUNT = 12
EXPECTED_TOTAL_RULE_COUNT = 96
