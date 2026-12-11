"""CardStudio 图形界面（T3）。

只用 Python 标准库（tkinter / threading / queue / pathlib / json），
不依赖任何第三方包，方便 T4 用 PyInstaller 打成 EXE。

与核心引擎的唯一耦合点是它的四个公开函数；
core 不可用时自动回落到 ``gui.mock_core``，界面可独立开发与演示。
"""
