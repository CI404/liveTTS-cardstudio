# -*- coding: utf-8 -*-
"""CardStudio 命令行入口（也给打包器与测试当冒烟入口用）。

子命令::

    python cli.py validate <path> [--mode auto|lcard|dir] [--json]
    python cli.py pack <src> -o out.lcard [--id X] [--name Y] [--subtitle Z]
                              [--author W] [--view-hint bust|full]
                              [--format auto|2|3] [--pmx <pmx>] [--hint-from <live2d 模型目录>]
                              [--language ja|zh|other]
                              [--json]
    python cli.py unpack <lcard> -d <dir> [--json]
    python cli.py inspect <lcard> [--json]
    python cli.py match-live2d --card <card.lcard|dir> --models <live2d 目录>
                              --out <bindings.json> [--json]

``pack --format``：``auto``（默认，有 pmx/gltf/image 内容写 v3、只有 live2d 内容写 v2）、
``2``、``3``。``--pmx`` 指定 PMX（相对素材目录或绝对路径；缺省自动找 ``*.pmx``）。
``--hint-from`` 从 Live2D 模型目录算 ``live2dHint`` 写进卡（需要 live2dkit）。
``--language`` 显式声明 v3 manifest 的 ``language``（显式声明；缺省按 ``vits/meta.json``
符号表推断；与推断冲突时 E8103 拒绝出卡）。
``match-live2d`` 调 live2dkit 匹配卡 ↔ 模型库并写 bindings.json（live2dkit 未合入时
打印明确错误并以退出码 2 退出）。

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
    language = report.get("language")
    if isinstance(language, dict):
        print(
            "  语言：voice=%s persona=%s lines=%s consistent=%s"
            % (
                language.get("voice"),
                language.get("persona"),
                language.get("lines"),
                language.get("consistent"),
            )
        )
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
        anim = contents.get("anim") or {}
        if isinstance(anim, dict) and anim.get("present"):
            print(
                "          anim=%s model=%s"
                % (anim.get("type") or "(缺失)", anim.get("model") or "(未填写)")
            )
        hint = contents.get("live2dHint") or {}
        if isinstance(hint, dict) and hint.get("present"):
            names = ", ".join(hint.get("names") or []) or "(无)"
            print(
                "          live2dHint names=%s paramSig=%s"
                % (names, hint.get("paramSig") or "(无)")
            )


def _print_report_summary(report):
    """pack 结束后打印 report.json 摘要一行（counts / textures.bytesDecoded / coverage）。"""
    if not isinstance(report, dict):
        return
    counts = report.get("counts") if isinstance(report.get("counts"), dict) else {}
    textures = report.get("textures") if isinstance(report.get("textures"), dict) else {}
    coverage = report.get("coverage") if isinstance(report.get("coverage"), dict) else {}
    decoded = textures.get("bytesDecoded")
    try:
        decoded_mb = float(decoded or 0) / (1024.0 * 1024.0)
    except (TypeError, ValueError):
        decoded_mb = 0.0
    print(
        "  report：counts vertices=%s triangles=%s materials=%s bones=%s morphs=%s；"
        "textures.bytesDecoded=%.1f MB；coverage keyBones=%s blink=%s mouth=%s blush=%s；"
        "sdef=%s"
        % (
            counts.get("vertices", 0),
            counts.get("triangles", 0),
            counts.get("materials", 0),
            counts.get("bones", 0),
            counts.get("morphs", 0),
            decoded_mb,
            coverage.get("keyBones", "?"),
            coverage.get("blink", False),
            coverage.get("mouth", False),
            coverage.get("blush", False),
            bool(report.get("sdef")),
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
    hint = None
    hint_from = getattr(args, "hint_from", "") or ""
    if hint_from:
        if not os.path.exists(hint_from):
            print("错误：Live2D 模型目录不存在：%s" % hint_from, file=sys.stderr)
            return EXIT_IO
        if not os.path.isdir(hint_from):
            print("错误：--hint-from 需要 Live2D 模型目录，不是文件：%s" % hint_from, file=sys.stderr)
            return EXIT_IO
        hint_result = api.hint_from_live2d(hint_from)
        if not hint_result.get("ok"):
            print("错误：%s" % hint_result.get("error"), file=sys.stderr)
            if hint_result.get("error_kind") == "live2dkit_missing":
                return EXIT_USAGE
            return EXIT_IO
        hint = hint_result.get("hint")
    pmx_arg = getattr(args, "pmx", None) or None
    if pmx_arg:
        candidate = pmx_arg if os.path.isabs(pmx_arg) else os.path.join(args.src, pmx_arg)
        if not os.path.isfile(candidate):
            print("错误：PMX 文件不存在：%s" % candidate, file=sys.stderr)
            return EXIT_IO
    result = api.pack(
        args.src,
        args.out,
        meta=meta,
        fmt=args.format,
        pmx=pmx_arg,
        live2d_hint=hint,
        language=args.language or None,
    )
    if args.json:
        _print_json(result)
    else:
        print("打包：%s → %s" % (args.src, args.out))
        if result.get("cancelled"):
            print("  已取消（半成品已清理）")
        if result.get("ok"):
            print(
                "  完成：%d 个条目 / %d 字节 → %s（manifest v%s）"
                % (
                    result.get("entries", 0),
                    result.get("bytes", 0),
                    result.get("out_path"),
                    result.get("manifest_version"),
                )
            )
        else:
            _print_pack_error(result.get("error"))
            if result.get("refused"):
                print("  素材校验未通过，未生成 .lcard。")
        _print_report_summary(result.get("report_json"))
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


def cmd_match_live2d(args):
    bad = _require(args.card)
    if bad is not None:
        return bad
    if not os.path.exists(args.models):
        print("错误：Live2D 模型库目录不存在：%s" % args.models, file=sys.stderr)
        return EXIT_IO
    if not os.path.isdir(args.models):
        print("错误：--models 需要目录：%s" % args.models, file=sys.stderr)
        return EXIT_IO
    result = api.match_live2d(args.card, args.models, args.out)
    if args.json:
        _print_json(result)
        if not result.get("ok"):
            print("错误：%s" % result.get("error"), file=sys.stderr)
    else:
        if not result.get("ok"):
            print("错误：%s" % result.get("error"), file=sys.stderr)
        else:
            print("Live2D 匹配：卡 %s（%s）" % (result.get("card_id") or "(无 id)", args.card))
            candidates = result.get("candidates") or []
            if candidates:
                print("  候选（按分数降序）：")
                for item in candidates[:10]:
                    print(
                        "    %s  score=%s  confidence=%s  basis=%s"
                        % (
                            item.get("modelId"),
                            item.get("score"),
                            item.get("confidence"),
                            ",".join(item.get("basis") or []) or "-",
                        )
                    )
                if len(candidates) > 10:
                    print("    …… 还有 %d 个候选" % (len(candidates) - 10))
            else:
                print("  没有匹配候选（score 阈值 20）")
            binding = result.get("binding")
            if binding:
                print(
                    "  自动绑定：%s → %s（%s，score=%s）"
                    % (
                        result.get("card_id") or "(无 id)",
                        binding.get("modelId"),
                        binding.get("confidence"),
                        (result.get("live2dMatch") or {}).get("score"),
                    )
                )
            else:
                print("  未自动绑定（没有 high/medium 候选）；候选项留给用户选择")
            print("  bindings：%s" % result.get("bindings_path"))
    if result.get("ok"):
        return EXIT_OK
    kind = result.get("error_kind")
    if kind == "live2dkit_missing":
        return EXIT_USAGE
    if kind == "io":
        return EXIT_IO
    return EXIT_INVALID


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="CardStudio 命令行：校验 / 打包 / 解包 / 体检 .lcard 角色卡",
    )
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="{validate,pack,unpack,inspect,match-live2d}",
    )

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
    p_pack.add_argument(
        "--format",
        choices=("auto", "2", "3"),
        default="auto",
        help="写入格式：auto（默认，按素材自动选 v2/v3）/ 2 / 3",
    )
    p_pack.add_argument("--pmx", default="", help="PMX 文件（相对素材目录或绝对路径；缺省自动找 *.pmx）")
    p_pack.add_argument(
        "--hint-from",
        dest="hint_from",
        default="",
        help="Live2D 模型目录：算出 live2dHint 写进卡（需要 live2dkit）",
    )
    p_pack.add_argument(
        "--language",
        choices=("ja", "zh", "other"),
        default="",
        help="显式声明 v3 manifest.language（缺省按 vits/meta.json 符号表推断）",
    )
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

    p_match = subparsers.add_parser(
        "match-live2d", help="按卡与 Live2D 模型库匹配并写 bindings.json"
    )
    p_match.add_argument("--card", required=True, help=".lcard 文件或卡目录")
    p_match.add_argument("--models", required=True, help="Live2D 模型库目录（或单个模型目录）")
    p_match.add_argument("--out", required=True, help="输出 bindings.json 路径")
    p_match.add_argument("--json", action="store_true", help="输出原始结果 JSON")
    p_match.set_defaults(func=cmd_match_live2d)

    return parser


def main(argv=None):
    _setup_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
