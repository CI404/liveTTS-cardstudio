# -*- coding: utf-8 -*-
"""CardStudio 核心引擎（纯逻辑层，无 GUI 依赖）。

对外只暴露 :mod:`core.api`：``from core.api import validate, pack, unpack,
inspect, build_manifest, hint_from_live2d, match_live2d``。
其它模块（constants/errors/rules/report/pmxlayout/live2d/...）是实现细节，
测试与工具可以直接引用，但 GUI / CLI 不应绕过 api。
"""
