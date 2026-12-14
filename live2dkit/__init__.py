# -*- coding: utf-8 -*-
"""live2dkit —— 角色卡 ↔ 用户 Live2D 模型库的扫描 / 提示 / 匹配 / 绑定。

对应 ``docs/PACKER_HANDOFF.md`` §12（v3 卡：Live2D 模型不随卡分发，由打包器负责匹配）。

对外接口（纯标准库）::

    live2dkit.scan_library(models_dir) -> dict           # §12.3 models.json
    live2dkit.build_hint(entry_or_model_dir) -> dict     # §12.2 live2dHint
    live2dkit.match(card_id, card_manifest, models_index) -> {"matches": [...]}  # §12.4
    live2dkit.read_bindings(path) -> dict                # §12.5；文件不存在 → 空骨架
    live2dkit.write_bindings(path, bindings) -> None     # §12.5 合并写盘，保留用户手选

细节（参数来源优先级、paramSig 定义、评分/阈值、已知限制）见同目录 ``README.md``。
"""

from .bindings import BINDINGS_VERSION, empty_bindings, read_bindings, write_bindings
from .match import MATCH_THRESHOLD, match, normalize_name
from .scan import build_hint, canonical_params, compute_param_sig, entry_stem, scan_library

__all__ = [
    "scan_library",
    "build_hint",
    "match",
    "read_bindings",
    "write_bindings",
    "empty_bindings",
    "BINDINGS_VERSION",
    "MATCH_THRESHOLD",
    "normalize_name",
    "compute_param_sig",
    "canonical_params",
    "entry_stem",
]

__version__ = "1.0.0"
