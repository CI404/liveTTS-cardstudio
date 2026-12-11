# -*- coding: utf-8 -*-
"""CardStudio 命令行入口（也给打包器与测试当冒烟入口用）。

子命令::

    python cli.py validate <path> [--mode auto|lcard|dir] [--json]
    python cli.py pack <src> -o out.lcard [--id X] [--name Y] [--subtitle Z]
                              [--author W] [--view-hint bust|full] [--json]
    python cli.py unpack <lcard> -d <dir> [--json]
    python cli.py inspect <lcard> [--json]

退出码（SPEC §9.4）::

    0  校验通过（无 error；warning/info 允许）
    1  校验失败（至少一个 error）
    2  命令行参数错误
    3  IO 错误（文件不存在 / 无权限 / 写盘失败 / 打包阶段 E7xxx）

``--json`` 输出原始 dict（ensure_ascii=False），供脚本消费；否则输出中文摘要。
"""

import argparse
import json
import os
import sys

from core import api

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2
EXIT_IO = 3

LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}


# ---------------------------------------------------------------------------
# 输出工具
# ---------------------------------------------------------------------------


def _setup_streams():
    """非 TTY 时强制 UTF-8，TTY 保持系统语言（中文 Windows 是 cp936）。

    为什么不在 TTY 上也强制 UTF-8：中文 Windows 控制台默认 cp936，
    强写 UTF-8 会让交互式使用变乱码；而管道/重定向的消费方（脚本、
    日志采集、其它程序）基本都按 UTF-8 解码，所以只对非 TTY 生效。

    ``sys.stdout`` / ``sys.stderr`` 在 ``--windowed`` 冻结环境里可能是 ``None``，
    必须判空；``isatty()`` / ``reconfigure()`` 失败时静默跳过。
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001 - 输出流能力不确定，不能因此让 CLI 崩掉
            pass


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _sorted_issues(issues):
    return sorted(
        issues,
        key=lambda item: (LEVEL_ORDER.get(item.get("level"), 9), str(item.get("code"))),
    )


def _print_issues(issues):
    if not issues:
        print("  没有发现问题。")
        return
    counts = {"error": 0, "warning": 0, "info": 0}
    for item in issues:
        counts[item.get("level", "info")] = counts.get(item.get("level", "info"), 0) + 1
    print(
        "  问题：错误 %d / 警告 %d / 提示 %d"
        % (counts.get("error", 0), counts.get("warning", 0), counts.get("info", 0))
    )
    for item in _sorted_issues(issues):
        location = item.get("path") or "-"
        print("  [%s] %s %s" % (item.get("level"), item.get("code"), location))
        print("      %s" % item.get("message"))
        hint = item.get("hint")
        if hint:
            print("      建议：%s" % hint)


def _print_report(report):
    print("  结果：%s" % ("通过" if report.get("ok") else "未通过"))
    print("  可解析：%s    可导入：%s" % (
        "是" if report.get("parsable") else "否",
        "是" if report.get("importable") else "否",
    ))
    _print_issues(report.get("issues") or [])
    normalized = report.get("normalized_manifest")
    if normalized:
        contents = normalized.get("contents") or {}
        avatar = contents.get("avatar") or {}
        voice = contents.get("voice") or {}
        print("  归一化：version=%s id=%s" % (normalized.get("version"), normalized.get("id")))
        print(
            "          avatar=%s voice=%s persona=%s lines=%s"
            % (
                avatar.get("entry") if avatar.get("present") else "(无)",
                voice.get("dir") if voice.get("present") else "(无)",
                contents.get("persona") or "(无)",
                contents.get("lines") or "(无)",
            )
        )


def _print_pack_error(error):
    if not error:
        return
    print("  打包失败：[%s] %s" % (error.get("code"), error.get("message")))
    hint = error.get("hint")
    if hint:
        print("      建议：%s" % hint)


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------


def _require(path, expect_dir=None):
    """检查输入路径；返回退出码或 ``None``。"""
    if not path:
        print("错误：没有提供路径", file=sys.stderr)
        return EXIT_IO
    if not os.path.exists(path):
        print("错误：路径不存在：%s" % path, file=sys.stderr)
        return EXIT_IO
    if expect_dir is True and not os.path.isdir(path):
        print("错误：不是素材目录：%s" % path, file=sys.stderr)
        return EXIT_IO
    if expect_dir is False and os.path.isdir(path):
        print("错误：需要 .lcard 文件，不是目录：%s" % path, file=sys.stderr)
        return EXIT_IO
    return None


def cmd_validate(args):
    bad = _require(args.path)
    if bad is not None:
        return bad
    report = api.validate(args.path, mode=args.mode)
    if args.json:
        _print_json(report)
    else:
        print("校验：%s" % args.path)
        _print_report(report)
    return EXIT_OK if report.get("ok") else EXIT_INVALID


def cmd_inspect(args):
    bad = _require(args.lcard)
    if bad is not None:
        return bad
    result = api.inspect(args.lcard)
    if args.json:
        _print_json(result)
    else:
        print("体检：%s" % args.lcard)
        print("  条目数：%d    解压后：%d 字节" % (result.get("entries", 0), result.get("uncompressed_bytes", 0)))
        top = result.get("top_level") or []
        print("  顶层：%s" % (", ".join(top) if top else "(空)"))
        manifest = result.get("manifest")
        if isinstance(manifest, dict):
            print(
                "  manifest：version=%s id=%s name=%s"
                % (manifest.get("version"), manifest.get("id"), manifest.get("name"))
            )
        else:
            print("  manifest：(读不到)")
        _print_report(result)
    return EXIT_OK if result.get("ok") else EXIT_INVALID


def cmd_pack(args):
    bad = _require(args.src, expect_dir=True)
    if bad is not None:
        return bad
    meta = {
        "id": args.id or "",
        "name": args.name or "",
        "subtitle": args.subtitle or "",
        "author": args.author or "",
        "view_hint": args.view_hint or "",
    }
    result = api.pack(args.src, args.out, meta=meta)
    if args.json:
        _print_json(result)
    else:
        print("打包：%s → %s" % (args.src, args.out))
        if result.get("cancelled"):
            print("  已取消（半成品已清理）")
        if result.get("ok"):
            print(
                "  完成：%d 个条目 / %d 字节 → %s"
                % (result.get("entries", 0), result.get("bytes", 0), result.get("out_path"))
            )
        else:
            _print_pack_error(result.get("error"))
            if result.get("refused"):
                print("  素材校验未通过，未生成 .lcard。")
        _print_report(result.get("report") or {})
        source_report = result.get("source_report")
        if source_report and not source_report.get("ok") and result.get("ok") is not True:
            print("  素材目录问题：")
            _print_issues(source_report.get("issues") or [])
    error = result.get("error") or {}
    if error.get("code"):
        return EXIT_IO
    return EXIT_OK if result.get("ok") else EXIT_INVALID


def cmd_unpack(args):
    bad = _require(args.lcard, expect_dir=False)
    if bad is not None:
        return bad
    result = api.unpack(args.lcard, args.dest)
    if args.json:
        _print_json(result)
    else:
        print("解包：%s → %s" % (args.lcard, result.get("dest_dir")))
        if result.get("ok"):
            print("  完成：%d 个条目" % result.get("entries", 0))
        else:
            _print_pack_error(result.get("error"))
            print("  解包未完成。")
        skipped = result.get("skipped") or []
        if skipped:
            print("  跳过不安全/重复条目 %d 个：%s" % (len(skipped), ", ".join(skipped[:5])))
        _print_report(result.get("report") or {})
    error = result.get("error") or {}
    if error.get("code"):
        return EXIT_IO
    if not result.get("ok"):
        return EXIT_INVALID
    return EXIT_OK if (result.get("report") or {}).get("ok") else EXIT_INVALID


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="CardStudio 命令行：校验 / 打包 / 解包 / 体检 .lcard 角色卡",
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="{validate,pack,unpack,inspect}")

    p_validate = subparsers.add_parser("validate", help="校验 .lcard 或素材目录")
    p_validate.add_argument("path", help=".lcard 文件路径或素材目录")
    p_validate.add_argument(
        "--mode", choices=("auto", "lcard", "dir"), default="auto", help="校验模式（默认 auto）"
    )
    p_validate.add_argument("--json", action="store_true", help="输出原始报告 JSON")
    p_validate.set_defaults(func=cmd_validate)

    p_pack = subparsers.add_parser("pack", help="把素材目录打包成 .lcard")
    p_pack.add_argument("src", help="素材目录")
    p_pack.add_argument("-o", "--out", required=True, help="输出 .lcard 路径")
    p_pack.add_argument("--id", dest="id", default="", help="卡 id（^[a-z0-9_-]{1,32}$）")
    p_pack.add_argument("--name", default="", help="卡名")
    p_pack.add_argument("--subtitle", default="", help="副标题")
    p_pack.add_argument("--author", default="", help="作者")
    p_pack.add_argument("--view-hint", dest="view_hint", choices=("bust", "full"), default="", help="外观取景建议")
    p_pack.add_argument("--json", action="store_true", help="输出原始结果 JSON")
    p_pack.set_defaults(func=cmd_pack)

    p_unpack = subparsers.add_parser("unpack", help="解包 .lcard 到目录")
    p_unpack.add_argument("lcard", help=".lcard 文件路径")
    p_unpack.add_argument("-d", "--dest", required=True, help="解包目标目录")
    p_unpack.add_argument("--json", action="store_true", help="输出原始结果 JSON")
    p_unpack.set_defaults(func=cmd_unpack)

    p_inspect = subparsers.add_parser("inspect", help="只体检不落盘")
    p_inspect.add_argument("lcard", help=".lcard 文件路径")
    p_inspect.add_argument("--json", action="store_true", help="输出原始结果 JSON")
    p_inspect.set_defaults(func=cmd_inspect)

    return parser


def main(argv=None):
    _setup_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
