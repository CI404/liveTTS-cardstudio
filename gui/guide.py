"""界面里的中文引导文案（最小素材清单直接搬进界面）。

为什么单独一个模块：打包页（空态引导）、体检页（空态提示）、帮助菜单的
「最小素材清单」对话框都要用同一段文字，集中放一处才不会各页说法不一致。
这些文字只服务界面显示，改文案不需要动代码逻辑。
"""

# 最小素材目录树（用户素材目录，不含 manifest.json，由 CardStudio 生成）。
# 用等宽字体显示，中间的箭头列是给用户的说明，不要去掉（它解释了"为什么必需"）。
MINIMAL_TREE = """素材目录（不需要 manifest.json，CardStudio 会自动生成）
我的角色/
├── persona.txt                 ← 人格 prompt（可选，建议有）
├── lines.json                  ← 台词库（可选）
├── live2d/                     ← 外观整棵目录，原样复制
│   ├── myrole.model3.json      ← 必需（外观入口）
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
        ├── accent_dict.json    ← 建议（缺了发音质量下降）
        └── kana_phoneme.json   ← 建议（缺了发音质量下降）"""

MINIMAL_SUMMARY = (
    "必需：vits/meta.json、vits/text2dur.ms、vits/mel2wav.ms　"
    "强烈建议：live2d/ 整棵目录、persona.txt　可选：lines.json"
)

# 打包页空态 / 体检页空态用同一段"怎么准备"的说明。
PREPARE_NOTES = """一次通过需要准备什么
· 语音（必需）：vits/meta.json、vits/text2dur.ms、vits/mel2wav.ms
  CardStudio 不转换 .pth 模型，只接受已转换好的 MS Lite 文件。
· 外观（强烈建议）：live2d/ 整棵目录原样复制，不要改 model3.json 里的相对路径。
· 人格（建议）：persona.txt —— App 运行时只认根目录这个文件名（UTF-8 无 BOM）。
· 台词（可选）：lines.json —— 打包器会复制到 vits/lines.json 并让清单指向它。
· 语音 G2P（建议）：vits/tts/accent_dict.json、vits/tts/kana_phoneme.json
  缺了能跑，但发音质量会静默下降。"""

# 打包器会自动完成的事，放在帮助对话框里，减少用户疑问。
AUTO_STEPS = """CardStudio 会自动完成
1. 扫描素材目录，识别 live2d/*.model3.json、vits/meta.json、persona.txt、lines.json。
2. 从 vits/meta.json 读 sample_rate，写进 manifest 的 contents.voice.sampleRate。
3. 按你填写的 ID / 名字 / 副标题 / 作者 / 取景生成 manifest（version=2）。
4. 把根目录 lines.json 复制到 vits/lines.json（运行时真正读取的是这一份）。
5. 递归校验 Live2D 引用，缺文件直接拒绝出包，不会打出坏卡。
6. 按本格式写 zip：清单在根、正斜杠、无目录条目。
7. 出包后自动再跑一次 .lcard 完整校验，把结果给你看。"""

CHECK_GUIDE = """先选择一个 .lcard 文件，再按「体检」查看结果。

体检会区分两件事：
· 结构可解析（parsable）：能读懂 zip 与 manifest，能解包、能重打包。
· 当前 App 可导入（importable）：App 的 validateManifest 会放行。

旧版 v1 卡（没有自带语音）常常是「结构完整，但当前 App 会拒绝导入」，
这不是文件损坏：用「打包」页补上 vits/ 重新打包即可修复。"""

__all__ = [
    "MINIMAL_TREE",
    "MINIMAL_SUMMARY",
    "PREPARE_NOTES",
    "AUTO_STEPS",
    "CHECK_GUIDE",
]
