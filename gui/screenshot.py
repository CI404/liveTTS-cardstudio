"""窗口截图（纯标准库：ctypes + GDI + zlib 手写 PNG）。

为什么自己写：交付要求 GUI 只用标准库，不能靠 PIL 截图；但验收需要真实界面
截图，所以在应用进程内用 Win32 GDI 抓自己的窗口，再用 zlib 编码 PNG。

非 Windows 上所有函数都返回 (False, 原因)，不影响导入。

用法：
    ok, msg = capture_window_png(root.winfo_id(), r"gui\\_smoke\\shot.png")
"""

from __future__ import annotations

import ctypes
import struct
import zlib
from ctypes import wintypes

GA_ROOT = 2
PW_RENDERFULLCONTENT = 2
DIB_RGB_COLORS = 0
BI_RGB = 0
SRCCOPY = 0x00CC0020
DWMWA_EXTENDED_FRAME_BOUNDS = 9


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


_SIGS_DONE = False


def _declare_win_api() -> None:
    """显式声明 argtypes/restype。

    64 位下 HDC/HBITMAP 是句柄（指针宽度），ctypes 默认按 32 位 int 处理会把
    高位截掉，导致 GetDIBits 偶发失败。只声明一次。
    """
    global _SIGS_DONE
    if _SIGS_DONE:
        return
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = wintypes.BOOL
    # DWM 的「可见边框」不含窗口阴影，用来裁掉截图四周的黑边。
    try:
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    except (AttributeError, OSError):
        pass
    _SIGS_DONE = True


def _visible_rect(hwnd: int):
    """窗口真实可见区域（不含 DWM 阴影）；拿不到返回 None。"""
    rect = wintypes.RECT()
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return rect
    except Exception:  # noqa: BLE001
        pass
    return None


def _crop_bgra(data: bytes, src_width: int, x: int, y: int, width: int, height: int) -> bytes:
    """从 BGRA 位图里裁一块（x/y 为左上角像素坐标）。"""
    if x == 0 and y == 0 and width == src_width and height * src_width * 4 == len(data):
        return data
    stride = src_width * 4
    out = bytearray()
    for row in range(y, y + height):
        start = row * stride + x * 4
        out += data[start:start + width * 4]
    return bytes(out)


def _write_png(path: str, width: int, height: int, bgra: bytes) -> None:
    """把 32 位 BGRA 像素写成 8 位 RGB PNG（filter=0，zlib 压缩）。"""
    stride = width * 4
    rows = []
    for y in range(height):
        line = bgra[y * stride:(y + 1) * stride]
        rgb = bytearray(width * 3)
        rgb[0::3] = line[2::4]  # B -> R 位
        rgb[1::3] = line[1::4]  # G
        rgb[2::3] = line[0::4]  # R -> B 位
        rows.append(b"\x00" + bytes(rgb))  # 每行前缀 filter type 0
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8bit RGB
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as fh:
        fh.write(png)


def _looks_blank(raw: bytes, width: int, height: int) -> bool:
    """抽样看是否只有一种颜色（PrintWindow 对某些窗口会画成空白）。"""
    total = width * height
    step = max(1, total // 2000)
    colors = set()
    for idx in range(0, total, step):
        off = idx * 4
        colors.add(raw[off:off + 3])
        if len(colors) > 3:
            return False
    return len(colors) <= 1


def _grab(hwnd: int) -> tuple[bool, str, tuple[int, int, bytes] | None]:
    """抓取窗口（含标题栏）为 BGRA 字节串。"""
    _declare_win_api()
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    h = wintypes.HWND(hwnd)

    rect = wintypes.RECT()
    if not user32.GetWindowRect(h, ctypes.byref(rect)):
        return False, "GetWindowRect 失败", None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return False, f"窗口尺寸异常：{width}x{height}", None

    hdc_win = user32.GetWindowDC(h)
    if not hdc_win:
        return False, "GetWindowDC 失败", None
    hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_win, width, height)
    old = None
    try:
        if not hdc_mem or not hbmp:
            return False, "创建内存 DC/位图失败", None
        old = gdi32.SelectObject(hdc_mem, hbmp)

        header = _BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # 负数 = 自上而下，省一次翻转
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = BI_RGB

        buf = ctypes.create_string_buffer(width * height * 4)

        def read_bits() -> bool:
            return bool(
                gdi32.GetDIBits(
                    hdc_mem, hbmp, 0, height, buf, ctypes.byref(header), DIB_RGB_COLORS
                )
            )

        # PrintWindow 能抓到被遮挡的窗口；抓完抽样判断是否空白，空白则回退到
        # 从屏幕 DC 直接 BitBlt（要求窗口当前可见）。
        drawn = bool(user32.PrintWindow(h, hdc_mem, PW_RENDERFULLCONTENT))
        if not drawn or not read_bits() or _looks_blank(buf.raw, width, height):
            hdc_screen = user32.GetDC(None)
            if not hdc_screen:
                return False, "PrintWindow 空白且 GetDC 失败", None
            try:
                gdi32.BitBlt(
                    hdc_mem, 0, 0, width, height, hdc_screen, rect.left, rect.top, SRCCOPY
                )
            finally:
                user32.ReleaseDC(None, hdc_screen)
            if not read_bits():
                return False, "回退截屏 GetDIBits 失败", None
            if _looks_blank(buf.raw, width, height):
                return False, "截图内容为空（当前会话可能没有可见桌面）", None

        data = bytes(buf.raw)
        visible = _visible_rect(hwnd)
        if visible is not None:
            x0 = max(0, visible.left - rect.left)
            y0 = max(0, visible.top - rect.top)
            crop_w = min(width - x0, visible.right - visible.left)
            crop_h = min(height - y0, visible.bottom - visible.top)
            if crop_w > 0 and crop_h > 0 and (x0 or y0 or crop_w != width or crop_h != height):
                data = _crop_bgra(data, width, x0, y0, crop_w, crop_h)
                width, height = crop_w, crop_h

        return True, f"PrintWindow={drawn}", (width, height, data)
    finally:
        if old:
            gdi32.SelectObject(hdc_mem, old)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(h, hdc_win)


def capture_window_png(hwnd: int, path: str) -> tuple[bool, str]:
    """抓取窗口（含标题栏）存成 PNG。返回 (ok, 说明)。"""
    if not hasattr(ctypes, "windll"):
        return False, "非 Windows 平台，截图不可用"
    try:
        _declare_win_api()
        root_hwnd = ctypes.windll.user32.GetAncestor(
            wintypes.HWND(hwnd), GA_ROOT
        ) or hwnd
        ok, msg, bitmap = _grab(root_hwnd)
        if not ok or bitmap is None:
            return False, msg
        width, height, data = bitmap
        _write_png(path, width, height, data)
        return True, f"{width}x{height} px（{msg}）"
    except Exception as exc:  # noqa: BLE001 - 截图失败绝不能拖垮冒烟流程
        return False, f"截图异常：{exc!r}"


__all__ = ["capture_window_png"]
