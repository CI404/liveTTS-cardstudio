#!/usr/bin/env python3
"""把 PNG 源图转成 Windows ICO（纯标准库，不用 PIL）。

原理：Vista 以后的 ICO 允许条目里直接放 PNG 数据流
（``ICONDIR`` + ``ICONDIRENTRY`` + 原始 PNG 字节），
所以不需要自己做 BMP/AND 掩码，也不需要第三方库。

两个来源：
* 源图正好等于目标尺寸 → 直接把原始 PNG 字节塞进条目（保留 alpha 通道）；
* 否则用 ``tkinter.PhotoImage`` 的 ``zoom``/``subsample`` 缩放再写 PNG
  （Tk 8.6 自带 PNG 编码；缩放用整数比例，所以每次缩放都是精确的，不糊）。

用法::

    python tools/make_ico.py                     # 默认读 tools/icon-src.png
    python tools/make_ico.py --sizes 16,32,48,256
    python tools/make_ico.py --no-tk             # 只允许"源图即 256"的直塞路径
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
ICO_HEADER = 6  # reserved(2) + type(2) + count(2)
ICO_ENTRY = 16

DEFAULT_SIZES = (16, 24, 32, 48, 64, 128, 256)
_SRC = Path(__file__).resolve().parent / "icon-src.png"
_DST = Path(__file__).resolve().parent / "CardStudio.ico"


# ---------------------------------------------------------------------------
# PNG / ICO 读写
# ---------------------------------------------------------------------------


def read_png_ihdr(data: bytes) -> dict:
    """读 PNG 的 IHDR。返回 width/height/bitdepth/colortype/alpha。"""
    if not data.startswith(PNG_SIG):
        raise ValueError("不是 PNG（签名不对）")
    if data[12:16] != b"IHDR":
        raise ValueError("第 1 个块不是 IHDR，文件可能损坏")
    width, height, bitdepth, colortype = struct.unpack(">IIBB", data[16:26])
    return {
        "width": width,
        "height": height,
        "bitdepth": bitdepth,
        "colortype": colortype,
        # 3=调色板(可带 tRNS)，4=灰度+alpha，6=RGBA
        "alpha": colortype in (4, 6) or b"tRNS" in data[:4096],
    }


def build_ico(entries: list[tuple[int, bytes]]) -> bytes:
    """entries = [(尺寸, PNG 字节)]，按尺寸升序排。"""
    count = len(entries)
    header = struct.pack("<HHH", 0, 1, count)
    offset = ICO_HEADER + ICO_ENTRY * count
    directory = b""
    blobs = b""
    for size, png in sorted(entries, key=lambda item: item[0]):
        if png[:8] != PNG_SIG:
            raise ValueError(f"{size}x{size} 条目的数据不是 PNG")
        if size > 256:
            raise ValueError(f"ICO 条目最大 256，收到 {size}")
        directory += struct.pack(
            "<BBBBHHII",
            0 if size == 256 else size,  # 宽（0 表示 256）
            0 if size == 256 else size,  # 高（0 表示 256）
            0,  # 调色板颜色数（真彩为 0）
            0,  # 保留
            1,  # planes
            32,  # bit count
            len(png),
            offset,
        )
        blobs += png
        offset += len(png)
    return header + directory + blobs


def parse_ico(data: bytes) -> list[dict]:
    """回读 ICO（自检用）：尺寸、字节数、偏移、内嵌 PNG 的真实宽高。"""
    reserved, kind, count = struct.unpack("<HHH", data[:ICO_HEADER])
    if reserved != 0 or kind != 1:
        raise ValueError("ICO 头不对")
    rows = []
    for index in range(count):
        base = ICO_HEADER + ICO_ENTRY * index
        (w, h, colors, _res, planes, bits, length, offset) = struct.unpack(
            "<BBBBHHII", data[base : base + ICO_ENTRY]
        )
        payload = data[offset : offset + length]
        declared = 256 if w == 0 else w
        actual = None
        if payload[:8] == PNG_SIG:
            width, height = struct.unpack(">II", payload[16:24])
            actual = (width, height, payload[24], payload[25])
        rows.append(
            {
                "declared": (256 if h == 0 else h, declared),
                "colors": colors,
                "planes": planes,
                "bits": bits,
                "bytes": length,
                "offset": offset,
                "png": actual,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# 缩放（tkinter）
# ---------------------------------------------------------------------------


def _exact_factor(source: int, target: int) -> tuple[int, int]:
    """找一个整数 zoom/subsample 组合，使 ``source * zoom / subsample == target``。

    先放大再缩小是为了让 1024 这种"不能被 48 整除"的源也能精确落到 48
    （1024*3/64 = 48）。找不到就抛错，绝不输出尺寸不对的条目。
    """
    for zoom in range(1, 9):
        scaled = source * zoom
        if scaled % target == 0:
            sub = scaled // target
            if sub >= 1:
                return zoom, sub
    raise ValueError(f"{source} 无法精确缩放到 {target}")


def render_with_tk(src: Path, sizes) -> dict:
    """用 Tk 生成各尺寸 PNG，返回 {尺寸: 字节}。Tk 不可用时抛 RuntimeError。"""
    import tempfile

    try:
        import tkinter as tk
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"tkinter 不可用：{exc}") from exc

    try:
        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法创建 Tk（没有桌面会话？）：{exc}") from exc
    root.withdraw()
    produced: dict[int, bytes] = {}
    cache: dict[int, object] = {}
    try:
        photo = tk.PhotoImage(file=str(src))
        with tempfile.TemporaryDirectory(prefix="cardstudio-ico-") as tmpdir:
            for size in sizes:
                zoom, sub = _exact_factor(photo.width(), size)
                base = photo
                if zoom > 1:
                    if zoom not in cache:
                        cache[zoom] = photo.zoom(zoom)
                    base = cache[zoom]
                thumb = base.subsample(sub) if sub > 1 else base
                if (thumb.width(), thumb.height()) != (size, size):
                    raise ValueError(
                        f"缩放结果不是 {size}x{size}：{thumb.width()}x{thumb.height()}"
                    )
                tmp = Path(tmpdir) / f"ico-{size}.png"
                thumb.write(str(tmp), format="png")
                produced[size] = tmp.read_bytes()
    finally:
        root.destroy()
    return produced


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def make_ico(src: Path, dst: Path, sizes, *, allow_tk: bool = True) -> int:
    raw = src.read_bytes()
    info = read_png_ihdr(raw)
    print(
        f"[ico] 源图：{src}\n"
        f"      {info['width']}x{info['height']}，bitdepth={info['bitdepth']}，"
        f"colortype={info['colortype']}，含 alpha={info['alpha']}，{len(raw)} 字节"
    )
    if info["width"] != info["height"]:
        raise SystemExit("[ico] 失败：源图不是正方形，ICO 要求正方形")
    if info["bitdepth"] != 8:
        print(f"[ico] 警告：bitdepth={info['bitdepth']}，只保证 8bit 的正确性")

    source_side = info["width"]
    usable = [s for s in sizes if s <= min(source_side, 256)]
    skipped = [s for s in sizes if s not in usable]
    if skipped:
        print(f"[ico] 跳过（超过源图尺寸或 ICO 上限 256）：{skipped}")

    entries: list[tuple[int, bytes]] = []
    via_tk: list[int] = []
    direct: list[int] = []
    # 源图正好是某个目标尺寸 → 原样直塞（连 alpha 都不用动）
    same = [s for s in usable if s == source_side]
    for size in same:
        entries.append((size, raw))
        direct.append(size)

    need = [s for s in usable if s not in same]
    if need:
        if not allow_tk:
            raise SystemExit(
                "[ico] 失败：源图不是 256x256，而 --no-tk 关掉了缩放；"
                "去掉 --no-tk 或先把源图缩到 256"
            )
        try:
            rendered = render_with_tk(src, need)
        except RuntimeError as exc:
            raise SystemExit(
                f"[ico] 失败：{exc}\n"
                "[ico] 提示：源图不是 256x256 时必须能建 Tk 才能缩放"
            ) from exc
        for size in need:
            entries.append((size, rendered[size]))
            via_tk.append(size)

    blob = build_ico(entries)
    dst.write_bytes(blob)

    # ---- 自检：回读产物，逐条核对声明尺寸 vs PNG 真实尺寸 ----
    rows = parse_ico(dst.read_bytes())
    print(f"\n[ico] 产物：{dst}")
    print("[ico] 尺寸表：")
    print("      尺寸    来源        条目字节   偏移    内嵌PNG(w x h,色深,类型)")
    bad = 0
    for row in rows:
        size = row["declared"][0]
        origin = "原始直塞" if size in direct else "Tk重编码"
        png = row["png"]
        if png is None:
            detail = "非 PNG 数据（异常）"
            bad += 1
        elif (png[0], png[1]) != (size, size):
            detail = f"{png[0]}x{png[1]}, {png[2]}bit, type{png[3]}  <-- 尺寸不符"
            bad += 1
        else:
            detail = f"{png[0]}x{png[1]}, {png[2]}bit, type{png[3]}"
        print(
            f"      {size:>3}x{size:<3} {origin:<10} {row['bytes']:>8}  "
            f"{row['offset']:>7}  {detail}"
        )
    total = len(blob)
    print(f"\n[ico] 条目数：{len(rows)}（原始直塞 {direct or '无'}，Tk 重编码 {via_tk or '无'}）")
    print(f"[ico] 文件总字节：{total}（{total / 1024:.1f} KB）")
    if bad:
        print(f"[ico] 自检失败：{bad} 个条目尺寸不符")
        return 1
    print("[ico] 自检通过：所有条目声明尺寸与内嵌 PNG 尺寸一致")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="PNG → 多尺寸 ICO（纯标准库）")
    parser.add_argument("--src", default=str(_SRC), help="源 PNG（默认 tools/icon-src.png）")
    parser.add_argument("--out", default=str(_DST), help="输出 ICO（默认 tools/CardStudio.ico）")
    parser.add_argument(
        "--sizes",
        default=",".join(str(s) for s in DEFAULT_SIZES),
        help="逗号分隔的尺寸列表，默认 16,24,32,48,64,128,256",
    )
    parser.add_argument("--no-tk", action="store_true", help="禁止用 tkinter 缩放（只支持 256 源图）")
    args = parser.parse_args(argv)

    sizes = sorted({int(item) for item in args.sizes.split(",") if item.strip()})
    try:
        return make_ico(Path(args.src), Path(args.out), sizes, allow_tk=not args.no_tk)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[ico] 失败：{type(exc).__name__}: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
