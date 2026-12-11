#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""build_voice_pack.py —— 经典 VITS 模型（.pth + config）→ LiveTTS 角色卡语音包。

用法（两种输入）：

    # A. 走 registry.json（推荐）
    python build_voice_pack.py --model HK416 -o E:\\out\\hk416_voice

    # B. 外部模型，直接给路径
    python build_voice_pack.py --pth G_latest.pth --config finetune_speaker.json \
        --name MY_VOICE -o E:\\out\\my_voice

产物（默认 card 布局，可直接 `CardStudio pack`）：

    <输出目录>/vits/
    ├── meta.json
    ├── text2dur.ms
    ├── mel2wav.ms
    └── tts/{accent_dict.json, kana_phoneme.json}

流程（照抄 E:\\liveTTS\\vits\\scripts 里已跑通的样板，只做参数化）：

    1 解析输入           registry / pth+config
    2 加载 torch 模型    并把 spline 换成 MSLite 友好版（关键，见下「坑 d」）
    3 导出两段 ONNX      text2dur / mel2wav
    4 算子审计 + 图改写   危险算子检查、Pow(x,2)→Mul
    5 数值对比           ONNX Runtime vs torch
    6 转 .ms             converter_lite（两个）
    7 benchmark          加载验证（动态 shape 报错属正常，见「坑 c」）
    8 写 meta.json
    9 生成 tts/          日语音素表（可用现成的兜底）
   10 CardStudio 校验

坑位（都是样板里已经解决过的，这里原样保留）：

    a. DLL 路径：converter_lite 依赖同目录 dll，子进程 PATH 必须包含
       tools/converter/converter 与 tools/converter/lib；
       benchmark.exe 需要 runtime/lib 与 runtime/third_party/glog。
    b. 成败不看 exit code：在 stdout+stderr 里找 SUCCESS / RESULT。
    c. 动态 shape 的模型 benchmark 会报 Build failed / negative dimension，
       这是正常的（运行时才 Resize），不算转换失败。
    d. 危险算子（NonZero / ScatterND / GatherND / GatherElements / CumSum /
       Loop / Scan）MSLite 2.5 CPU 后端支持极差，converter 会把整条计算链
       优化掉，端侧拿到全零 buffer 且不报错 —— 所以必须：
         * 先把 vits.modules 里的 spline 换成 vits.transforms_mobile 的版本；
         * 导出后做算子审计，命中危险算子直接判失败（--allow-risky-ops 可放行）。
       另外 Pow(x,2) 在 MSLite 没有 CPU kernel，改写成 Mul(x,x)。
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "config.json"

#: MSLite 2.5 CPU 后端支持不好的算子：命中就说明「转过去也是全零 buffer」
DEFAULT_BAD_OPS = (
    "NonZero", "ScatterND", "GatherND", "GatherElements", "CumSum", "Loop", "Scan",
    "RandomNormalLike", "RandomNormal",
)

#: benchmark 里这些输出属于「动态 shape 未 Resize」的正常表现
BENCH_DYNAMIC_MARKERS = (
    "Build failed", "negative dimension", "negative dim", "Invalid dimension",
    "FindBackendKernel", "Resize", "Malloc failed",
)
#: benchmark 里这些输出是真失败
BENCH_FATAL_MARKERS = (
    "Not a MindSpore model", "model path is invalid", "Load Model Failed",
    "LoadModel failed", "Open file failed",
)

MIN_MS_BYTES = 1 << 20  # 小于 1 MiB 的 .ms 一定不对

builtin_print = print


def out(msg: str = "") -> None:
    builtin_print(msg, flush=True)


# ---------------------------------------------------------------------------
# 错误类型
# ---------------------------------------------------------------------------


class PackError(Exception):
    """带「可读原因 + 处理建议」的步骤内失败。"""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.message = message
        self.hint = hint


# ---------------------------------------------------------------------------
# 计时 / 进度
# ---------------------------------------------------------------------------


class Steps:
    """每一步打印标题 + 耗时，最后汇总成表。"""

    def __init__(self, total: int):
        self.total = total
        self.index = 0
        self.rows: list[dict] = []
        self.t_start = time.perf_counter()

    @contextlib.contextmanager
    def do(self, title: str):
        self.index += 1
        t0 = time.perf_counter()
        out(f"\n[{self.index}/{self.total}] {title} ...")
        info = {"title": title, "sec": 0.0, "notes": []}
        try:
            yield info
        except BaseException:
            info["sec"] = time.perf_counter() - t0
            self.rows.append(info)
            raise
        info["sec"] = time.perf_counter() - t0
        self.rows.append(info)
        tail = ("  " + "；".join(info["notes"])) if info["notes"] else ""
        out(f"    ✓ 完成 {title} {info['sec']:.1f}s{tail}")

    def summary(self) -> str:
        total = time.perf_counter() - self.t_start
        lines = ["", "=" * 66, "耗时统计", "=" * 66]
        for row in self.rows:
            lines.append(f"  {row['title']:<28s} {row['sec']:8.1f}s")
        lines.append(f"  {'合计':<28s} {total:8.1f}s")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 配置：config.json + 环境变量 + 命令行
# ---------------------------------------------------------------------------


ENV_KEYS = {
    "livetts_root": ("LIVETTS_ROOT", "VITS_CONVERTER_LIVETTS_ROOT"),
    "converter_root": ("LIVETTS_MSLITE_ROOT", "VITS_CONVERTER_MSLITE_ROOT"),
    "registry": ("LIVETTS_REGISTRY", "VITS_CONVERTER_REGISTRY"),
    "work_dir": ("LIVETTS_CONVERTER_WORK",),
    "cardstudio_cli": ("CARSTUDIO_CLI", "CARDSTUDIO_CLI"),
    "python": ("VITS_CONVERTER_PYTHON",),
}


def load_config(args) -> dict:
    """优先级：命令行 > 环境变量 > config.json > 内置默认值。"""
    cfg: dict = {
        "livetts_root": r"E:\liveTTS",
        "converter_root": r"E:\liveTTS\tools\mslite\mslite-2.5.0\mindspore-lite-2.5.0-win-x64",
        "registry": r"E:\liveTTS\vits\registry.json",
        "work_dir": str(SCRIPT_DIR / "_work"),
        "cardstudio_cli": r"E:\liveTTS\cardstudio\cli.py",
        "python": "",
        "opset": 17,
        "test_text": "指揮官、準備ができました。",
        "lang": "auto",
        "speaker_sid": 0,
        "converter_timeout": 1800,
        "dangerous_ops": list(DEFAULT_BAD_OPS),
        "tts_fallback_dirs": [r"E:\liveTTS\vits\onnx\hk416_mobile"],
    }
    if CONFIG_PATH.is_file():
        try:
            file_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise PackError(
                f"读不懂配置文件 {CONFIG_PATH}：{exc}",
                "config.json 必须是合法 JSON；可以先把它改名，让脚本用内置默认值。",
            )
        if isinstance(file_cfg, dict):
            cfg.update({k: v for k, v in file_cfg.items() if v not in (None, "")})
    for key, env_names in ENV_KEYS.items():
        for env_name in env_names:
            value = os.environ.get(env_name)
            if value:
                cfg[key] = value
                break
    # 命令行覆盖
    if args.converter_root:
        cfg["converter_root"] = args.converter_root
    if args.registry:
        cfg["registry"] = args.registry
    if args.work:
        cfg["work_dir"] = args.work
    if args.livetts_root:
        cfg["livetts_root"] = args.livetts_root
    if args.python:
        cfg["python"] = args.python
    return cfg


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def mb(num: float) -> str:
    return f"{num / 1e6:.1f} MB"


def human_sec(sec: float) -> str:
    if sec < 60:
        return f"{sec:.1f}s"
    minutes, rest = divmod(sec, 60)
    return f"{int(minutes)}m{rest:04.1f}s"


def run_tool(cmd: list[str], env_paths: list[Path], timeout: int, cwd: Path | None = None):
    """跑 MSLite 工具：只给最小环境（PATH 前置 dll 目录）。

    样板 export_dp_mobile.py 的做法就是这个 —— 继承整个 os.environ 反而容易
    让系统 PATH 里的同名 dll 抢先被加载。
    """
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    temp = os.environ.get("TEMP", r"C:\Windows\Temp")
    env = {
        "SystemRoot": system_root,
        "SystemDrive": os.environ.get("SystemDrive", "C:"),
        "windir": system_root,
        "TEMP": temp,
        "TMP": os.environ.get("TMP", temp),
        "PATH": ";".join([str(p) for p in env_paths] + [str(Path(system_root) / "System32")]),
    }
    try:
        return subprocess.run(
            cmd, capture_output=True, timeout=timeout,
            encoding="utf-8", errors="replace", env=env,
            cwd=str(cwd) if cwd else None,
        )
    except FileNotFoundError as exc:
        raise PackError(
            f"调不起外部工具：{cmd[0]}（{exc.__class__.__name__}）",
            "确认 --converter-root 指向 mindspore-lite-*-win-x64 根目录，且 tools 下有 exe。",
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise PackError(
            f"外部工具超时（{timeout}s）：{Path(cmd[0]).name}",
            "大模型转换可能要十几分钟；可用 --converter-timeout 放大超时。",
        ) from exc


def tail_lines(text: str, count: int = 25) -> str:
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return "\n".join("      " + ln for ln in lines[-count:])


# ---------------------------------------------------------------------------
# 输入解析
# ---------------------------------------------------------------------------


def resolve_inputs(args, cfg) -> dict:
    """--model 走 registry，或 --pth/--config 直接给。"""
    if args.model:
        if args.pth or args.config:
            raise PackError(
                "--model 与 --pth/--config 不能同时给",
                "registry 里有的模型用 --model；外部模型用 --pth + --config。",
            )
        registry = Path(cfg["registry"])
        if not registry.is_file():
            raise PackError(
                f"找不到 registry：{registry}",
                "用 --registry 指定，或改用 --pth/--config 直接给模型路径。",
            )
        data = json.loads(registry.read_text(encoding="utf-8-sig"))
        entries = data.get("models") or []
        match = next(
            (e for e in entries if str(e.get("name", "")).lower() == args.model.lower()), None
        )
        if match is None:
            names = [str(e.get("name")) for e in entries]
            raise PackError(
                f"registry 里没有模型 {args.model!r}",
                f"可选：{', '.join(names) if names else '(空)'}",
            )

        def _abs(rel: str) -> Path:
            p = Path(rel)
            return p if p.is_absolute() else registry.parent / p

        pth = _abs(match["checkpoint"])
        config = _abs(match["config"])
        name = args.name or str(match["name"])
        symbols = match.get("symbols", "auto")
        note = str(match.get("note", ""))
        source = f"registry: {registry}"
    else:
        if not args.pth or not args.config:
            raise PackError(
                "必须给 --model，或者同时给 --pth 与 --config",
                "示例：--model HK416  ／  --pth G_latest.pth --config finetune_speaker.json",
            )
        pth = Path(args.pth).expanduser()
        config = Path(args.config).expanduser()
        name = args.name or pth.stem
        symbols = "auto"
        note = ""
        source = "命令行 --pth/--config"
        if not args.name:
            out(f"    [提示] 没给 --name，角色名暂用 checkpoint 文件名 {name!r}；"
                f"建议用 --name 指定（它会写进 meta.json 的 name）")

    for label, path in (("checkpoint", pth), ("config", config)):
        if not path.is_file():
            raise PackError(
                f"{label} 不存在：{path}",
                "路径写错，或模型没下载完整。",
            )
    out(f"    模型名    {name}")
    out(f"    checkpoint {pth}  ({mb(pth.stat().st_size)})")
    out(f"    config     {config}")
    out(f"    来源       {source}")
    if note:
        out(f"    备注       {note}")
    return {"name": name, "pth": pth, "config": config, "symbols": symbols}


# ---------------------------------------------------------------------------
# 模型加载（必须在建模型前打 spline 补丁）
# ---------------------------------------------------------------------------


class Text2Dur:
    """占位符，真正的类在 _build_wrappers 里按需构造（需要 torch 已导入）。"""


def load_vits_model(inputs: dict, cfg: dict):
    livetts = Path(cfg["livetts_root"])
    vits_src = livetts / "vits" / "src"
    if not vits_src.is_dir():
        raise PackError(
            f"找不到 vits 源码目录：{vits_src}",
            "用 --livetts-root 指向含 vits/src 的 liveTTS 根目录。",
        )
    if str(vits_src) not in sys.path:
        sys.path.insert(0, str(vits_src))

    try:
        import torch  # noqa: F401
        import vits.modules as vits_modules
        from vits.transforms_mobile import piecewise_rational_quadratic_transform_mobile
        from vits.loader import VitsModel
    except ImportError as exc:
        raise PackError(
            f"导入 vits 依赖失败：{exc}",
            "确认用 vits-upgrade 的 venv python（torch / onnx / onnxruntime 都要有）。",
        ) from exc

    # ---- 坑 d 的关键一步：换成 MSLite 友好的 spline（必须在实例化前） ----
    vits_modules.piecewise_rational_quadratic_transform = (
        piecewise_rational_quadratic_transform_mobile
    )
    out("    spline 已换成 transforms_mobile 版（去掉 NonZero/ScatterND/GatherND/CumSum）")

    try:
        model = VitsModel(
            inputs["name"], str(inputs["config"]), str(inputs["pth"]),
            device="cpu", symbols=inputs["symbols"], verbose=False,
        )
    except Exception as exc:  # noqa: BLE001 - 用户要读得懂的原因
        raise PackError(
            f"加载模型失败：{type(exc).__name__}: {exc}",
            "常见原因：config 与权重不配套（symbols / n_speakers 对不上）、"
            "checkpoint 不是 state_dict 或 {'model': ...} 结构、权重损坏。"
            "可以先用 vits/scripts/probe_model.py 看一眼。",
        ) from exc

    spec = model.spec
    out(f"    {spec.summary()}")
    for warning in spec.warnings:
        out(f"    [warn] {warning}")
    if spec.sample_rate not in (22050, 24000, 44100, 48000):
        out(f"    [warn] 采样率 {spec.sample_rate} 不在 CardStudio 白名单（W5001）")
    return model


# ---------------------------------------------------------------------------
# 导出两段 ONNX
# ---------------------------------------------------------------------------


def _build_wrappers(torch, net):
    """A: text2dur / C: mel2wav（照抄 export_onnx_v2.py 的两段式结构）。

    两段都自己算 g = emb_g(sid)，不再跨模型传 g —— 这是 v2 修掉「xh 是孤立输出、
    converter 把它整条链优化掉」问题的关键。中间值全是模型内部变量。
    """

    class Text2Dur(torch.nn.Module):
        def __init__(self, net_):
            super().__init__()
            self.net = net_

        def forward(self, x, x_lengths, sid):
            net_ = self.net
            xh, m_p, logs_p, x_mask = net_.enc_p(x, x_lengths)
            g = net_.emb_g(sid).unsqueeze(-1)

            dp = net_.dp
            h = dp.pre(xh)
            if dp.cond is not None:
                h = h + dp.cond(g)
            h = dp.convs(h, x_mask)
            h = dp.proj(h) * x_mask
            flows = list(reversed(dp.flows))
            flows = flows[:-2] + [flows[-1]]  # 与原实现一致：去掉一个无用的 vflow
            z = torch.zeros(h.size(0), 2, h.size(2), device=h.device, dtype=h.dtype)
            for flow in flows:
                z = flow(z, x_mask, g=h, reverse=True)
            z0, _ = torch.split(z, [1, 1], 1)
            return m_p, logs_p, x_mask, z0 * x_mask

    class Mel2Wav(torch.nn.Module):
        def __init__(self, net_):
            super().__init__()
            self.net = net_

        def forward(self, z_p, y_mask, sid):
            net_ = self.net
            g = net_.emb_g(sid).unsqueeze(-1)
            z = net_.flow(z_p, y_mask, g=g, reverse=True)
            return net_.dec(z * y_mask, g=g)

    return Text2Dur(net).eval(), Mel2Wav(net).eval()


def export_onnx(model, cfg: dict, work_onnx: Path, force: bool) -> dict:
    import numpy as np
    import torch

    name = model.spec.name
    path_a = work_onnx / f"{name}.text2dur.onnx"
    path_c = work_onnx / f"{name}.mel2wav.onnx"
    reuse = (path_a.is_file() and path_c.is_file()
             and path_a.stat().st_size > MIN_MS_BYTES
             and path_c.stat().st_size > MIN_MS_BYTES and not force)

    sid = int(cfg["speaker_sid"])
    if not 0 <= sid < model.spec.n_speakers:
        raise PackError(
            f"--speaker-sid {sid} 越界（该模型 0..{model.spec.n_speakers - 1}）",
            "导出用的示例说话人必须存在。",
        )

    text = cfg["test_text"]
    lang = cfg["lang"]
    try:
        ids, cleaned = model.tokenize(text, lang=lang)
    except Exception as exc:  # noqa: BLE001
        raise PackError(
            f"文本清洗失败：{type(exc).__name__}: {exc}",
            f"导出用的测试文本是 {text!r}（--text 可换）。"
            "如果模型不支持这种语言，换一段该模型支持的语言再试。",
        ) from exc
    out(f"    测试文本 {text!r} -> {cleaned!r}（{len(ids)} 个符号 id，含 add_blank 交错）")

    net = model.net
    part_a, part_c = _build_wrappers(torch, net)
    T = len(ids)
    x = torch.LongTensor([ids])
    x_len = torch.LongTensor([T])
    sid_t = torch.LongTensor([sid])

    with torch.no_grad():
        m_p, logs_p, x_mask, logw = part_a(x, x_len, sid_t)
        w = torch.exp(logw) * x_mask
        # 与 v2 样板一致：clamp_min(1) 只为造参考参考信号，不参与导出
        w_ceil = torch.ceil(w).clamp_min(1)
        y_len = int(w_ceil.sum())
        y_mask = torch.ones(1, 1, y_len)
        attn = torch.zeros(1, 1, y_len, T)
        pos = 0
        for i, count in enumerate(w_ceil[0, 0].to(torch.int32).tolist()):
            if count > 0:
                attn[0, 0, pos:pos + count, i] = 1.0
            pos += count
        m_e = torch.matmul(attn.squeeze(1), m_p.transpose(1, 2)).transpose(1, 2)
        lp_e = torch.matmul(attn.squeeze(1), logs_p.transpose(1, 2)).transpose(1, 2)
        torch.manual_seed(20241126)
        z_p = m_e + torch.randn_like(m_e) * torch.exp(lp_e) * 0.667
        audio = part_c(z_p, y_mask, sid_t)

    dur = audio.shape[-1] / model.sample_rate
    peak = float(audio.abs().max())
    out(f"    [shape] T_text={T} T_mel={y_len} audio={y_len * model.spec.hop_length} 点 ≈ {dur:.2f}s  "
        f"logw∈[{float(logw.min()):.2f},{float(logw.max()):.2f}]  peak={peak:.3f}")
    if not np.isfinite(float(audio.abs().sum())):
        raise PackError(
            "torch 参考推理出现 NaN/Inf",
            "模型权重或 config 有问题；先在 PC 上用 vits/scripts/synth_samples.py 验证模型本身能出声。",
        )
    if peak < 1e-4:
        out("    [warn] 参考音频几乎无声，导出仍继续（端侧以此为准）")

    ref = {
        "ids": ids, "cleaned": cleaned, "T": T, "y_len": y_len, "sid": sid,
        "m_p": m_p.numpy(), "logs_p": logs_p.numpy(), "x_mask": x_mask.numpy(),
        "logw": logw.numpy(), "z_p": z_p.numpy(), "y_mask": y_mask.numpy(),
        "audio": audio.numpy().reshape(-1),
        "sample_rate": model.sample_rate,
        "feeds": {
            "x": x.numpy(), "x_lengths": x_len.numpy(), "sid": sid_t.numpy(),
            "z_p": z_p.numpy(), "y_mask": y_mask.numpy(),
        },
    }

    if reuse:
        out(f"    复用已有 ONNX（--force 可强制重导）：")
        out(f"      {path_a.name}  {mb(path_a.stat().st_size)}")
        out(f"      {path_c.name}  {mb(path_c.stat().st_size)}")
        ref["reused"] = True
        return {"text2dur": path_a, "mel2wav": path_c, "ref": ref}

    opset = int(cfg["opset"])
    try:
        torch.onnx.export(
            part_a, (x, x_len, sid_t), str(path_a),
            input_names=["x", "x_lengths", "sid"],
            output_names=["m_p", "logs_p", "x_mask", "logw"],
            dynamic_axes={"x": {1: "T_text"}, "m_p": {2: "T_text"}, "logs_p": {2: "T_text"},
                          "x_mask": {2: "T_text"}, "logw": {2: "T_text"}},
            opset_version=opset, do_constant_folding=True, dynamo=False,
        )
        torch.onnx.export(
            part_c, (z_p, y_mask, sid_t), str(path_c),
            input_names=["z_p", "y_mask", "sid"], output_names=["audio"],
            dynamic_axes={"z_p": {2: "T_mel"}, "y_mask": {2: "T_mel"}, "audio": {2: "T_audio"}},
            opset_version=opset, do_constant_folding=True, dynamo=False,
        )
    except Exception as exc:  # noqa: BLE001
        raise PackError(
            f"ONNX 导出失败：{type(exc).__name__}: {exc}",
            "常见原因：torch 版本与 opset 不匹配（--opset 可调，样板用 17）、"
            "或模型里有 torch.onnx 不支持的动态控制流。",
        ) from exc

    out(f"      {path_a.name}  {mb(path_a.stat().st_size)}")
    out(f"      {path_c.name}  {mb(path_c.stat().st_size)}")
    ref["reused"] = False
    return {"text2dur": path_a, "mel2wav": path_c, "ref": ref}


# ---------------------------------------------------------------------------
# 算子审计 + 图改写（Pow(x,2) -> Mul(x,x)）
# ---------------------------------------------------------------------------


def _candidate_consts(graph):
    from onnx import numpy_helper

    consts = {}
    for init in graph.initializer:
        consts[init.name] = numpy_helper.to_array(init)
    for node in graph.node:
        if node.op_type == "Constant":
            for attr in node.attribute:
                if attr.name == "value":
                    consts[node.output[0]] = numpy_helper.to_array(attr.t)
    return consts


def rewrite_pow_to_mul(graph) -> int:
    """MSLite 没有 Pow 的 CPU kernel（PowFusion 构建失败），Pow(x,2) 换 Mul(x,x)。

    照抄 vits/scripts/rewrite_onnx.py 的规则，只处理指数恒为 2 的情形。
    """
    import numpy as np

    consts = _candidate_consts(graph)
    changed = 0
    for node in graph.node:
        if node.op_type != "Pow" or len(node.input) < 2:
            continue
        value = consts.get(node.input[1])
        if value is None or np.asarray(value).size != 1:
            continue
        if float(np.asarray(value).reshape(-1)[0]) != 2.0:
            continue
        base = node.input[0]
        node.op_type = "Mul"
        del node.input[:]
        node.input.extend([base, base])
        del node.attribute[:]
        changed += 1
    return changed


def audit_and_rewrite(onnx_files: dict, cfg: dict, force_fix: bool) -> dict:
    import onnx

    bad_ops = set(cfg["dangerous_ops"])
    report = {}
    for key, path in onnx_files.items():
        model = onnx.load(str(path))
        n_fix = rewrite_pow_to_mul(model.graph)
        if n_fix:
            onnx.checker.check_model(model)
            onnx.save(model, str(path))
            model = onnx.load(str(path))
            out(f"    {path.name}: 图改写 Pow(x,2)→Mul {n_fix} 处")
        ops = collections.Counter(node.op_type for node in model.graph.node)
        hit = sorted(set(ops) & bad_ops)
        report[key] = {"ops": dict(sorted(ops.items())), "dangerous": hit, "rewrites": n_fix}
        out(f"    {path.name}")
        out(f"      算子统计 {dict(sorted(ops.items()))}")
        if hit:
            out(f"      ✗ 危险算子 {hit}")
        else:
            out(f"      危险算子 无 ✓")
    total_bad = sum(len(v["dangerous"]) for v in report.values())
    if total_bad and not force_fix:
        detail = ", ".join(
            f"{k}: {v['dangerous']}" for k, v in report.items() if v["dangerous"]
        )
        raise PackError(
            f"ONNX 里出现 MSLite 2.5 支持很差的算子（{detail}）",
            "这些算子会让 converter 把整条计算链优化掉，端侧拿到全零 buffer 还不报错。"
            "先确认 vits.modules 的 spline 已替换为 transforms_mobile 版本；"
            "确实要强行走（会得到静音）再加 --allow-risky-ops。",
        )
    return report


# ---------------------------------------------------------------------------
# 数值对比（ONNX Runtime vs torch）
# ---------------------------------------------------------------------------


def verify_numeric(onnx_files: dict, ref: dict, cfg: dict, allow_mismatch: bool) -> dict:
    import numpy as np
    import onnxruntime as ort

    feeds = ref["feeds"]
    try:
        sess_a = ort.InferenceSession(str(onnx_files["text2dur"]), providers=["CPUExecutionProvider"])
        sess_c = ort.InferenceSession(str(onnx_files["mel2wav"]), providers=["CPUExecutionProvider"])
        oa = sess_a.run(None, {"x": feeds["x"], "x_lengths": feeds["x_lengths"], "sid": feeds["sid"]})
        audio = sess_c.run(None, {"z_p": feeds["z_p"], "y_mask": feeds["y_mask"],
                                  "sid": feeds["sid"]})[0]
    except Exception as exc:  # noqa: BLE001
        raise PackError(
            f"ONNX Runtime 跑不起来导出的模型：{type(exc).__name__}: {exc}",
            "通常是导出坏了（opset / 自定义算子）；删掉 _work 下对应 .onnx 后加 --force 重导。",
        ) from exc

    def rel(a, b):
        a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
        return float(np.abs(a - b).max() / (np.abs(b).max() + 1e-9))

    errs = {
        "m_p": rel(oa[0], ref["m_p"]),
        "logs_p": rel(oa[1], ref["logs_p"]),
        "x_mask": rel(oa[2], ref["x_mask"]),
        "logw": rel(oa[3], ref["logw"]),
        "audio": rel(audio.reshape(-1), ref["audio"]),
    }
    for key, value in errs.items():
        out(f"    {key:<7s} rel_err = {value:.2e}")
    audio_ref = ref["audio"]
    if audio.shape[-1] == audio_ref.shape[0]:
        noise = float(np.sum((audio_ref - audio.reshape(-1)) ** 2))
        snr = 10 * np.log10(float(np.sum(audio_ref ** 2)) / max(noise, 1e-12))
        out(f"    audio   长度一致（{audio_ref.shape[0]} 点），SNR = {snr:.1f} dB")
        errs["snr_db"] = snr
    else:
        out(f"    ✗ audio 长度不一致：onnx {audio.shape[-1]} vs torch {audio_ref.shape[0]}")

    worst = max(errs[k] for k in ("m_p", "logs_p", "logw", "audio"))
    if worst > 1e-2:
        message = f"ONNX 与 torch 数值偏差过大（max rel_err={worst:.2e}）"
        if not allow_mismatch:
            raise PackError(
                message,
                "导出的图与 torch 前向不等价，转出来的 .ms 会读错/乱码。"
                "先别慌着转：确认 opset（--opset）、torch 版本，"
                "确实怀疑是浮点噪声才加 --allow-mismatch。",
            )
        out(f"    [warn] {message}（--allow-mismatch 已放行）")
    elif worst > 1e-3:
        out(f"    [warn] 偏差略大（{worst:.2e}），仍在可接受范围")
    else:
        out("    数值一致 ✓")
    return errs


# ---------------------------------------------------------------------------
# 转 .ms
# ---------------------------------------------------------------------------


def check_toolchain(cfg: dict) -> dict:
    root = Path(cfg["converter_root"])
    conv = root / "tools" / "converter" / "converter" / "converter_lite.exe"
    bench = root / "tools" / "benchmark" / "benchmark.exe"
    missing = [
        str(p) for p in (
            conv, bench,
            root / "tools" / "converter" / "lib",
            root / "runtime" / "lib",
        ) if not p.exists()
    ]
    if missing:
        raise PackError(
            "MSLite 工具链不完整，缺：" + "；".join(missing),
            "用 --converter-root 指向 mindspore-lite-2.5.0-win-x64 根目录"
            "（或设环境变量 LIVETTS_MSLITE_ROOT）。",
        )
    return {"root": root, "converter": conv, "benchmark": bench}


def convert_to_ms(tools: dict, onnx_path: Path, ms_path: Path, cfg: dict,
                  force: bool) -> dict:
    root = tools["root"]
    ms_path.parent.mkdir(parents=True, exist_ok=True)
    if ms_path.is_file() and ms_path.stat().st_size >= MIN_MS_BYTES and not force:
        out(f"      {ms_path.name} 已存在（{mb(ms_path.stat().st_size)}），跳过转换"
            f"（--force 可重转）")
        return {"path": ms_path, "sec": 0.0, "skipped": True}

    env_paths = [root / "tools" / "converter" / "converter", root / "tools" / "converter" / "lib"]
    cmd = [
        str(tools["converter"]), "--fmk=ONNX",
        f"--modelFile={onnx_path}", f"--outputFile={ms_path.with_suffix('')}",
    ]
    out(f"      converter_lite {onnx_path.name} → {ms_path.name}（可能要几分钟）")
    t0 = time.perf_counter()
    result = run_tool(cmd, env_paths, int(cfg["converter_timeout"]), cwd=ms_path.parent)
    sec = time.perf_counter() - t0
    text = (result.stdout or "") + (result.stderr or "")
    result_lines = [ln.strip() for ln in text.splitlines() if "RESULT" in ln]

    # 坑 b：成败不看 exit code，看输出里的 SUCCESS / RESULT
    ok = "SUCCESS" in text.upper() and ms_path.is_file() and ms_path.stat().st_size >= MIN_MS_BYTES
    if not ok:
        reason = "输出里没有 SUCCESS，且产物缺失或体积异常"
        if result_lines:
            reason = result_lines[-1]
        elif "FAILED" in text.upper():
            reason = "converter 报 FAILED"
        hint = (
            "先看上面的 converter 输出：\n" + tail_lines(text) +
            "\n      常见原因：ONNX 里有 MSLite 不支持的算子（危险算子）、"
            "opset 太新、模型文件被占用/磁盘满。"
        )
        raise PackError(f"{ms_path.name} 转换失败：{reason}", hint)

    out(f"      {ms_path.name}  {mb(ms_path.stat().st_size)}  用时 {human_sec(sec)}")
    if result_lines:
        out(f"      {result_lines[-1]}")
    return {"path": ms_path, "sec": sec, "skipped": False}


# ---------------------------------------------------------------------------
# benchmark 加载验证
# ---------------------------------------------------------------------------


def benchmark_ms(tools: dict, ms_path: Path, cfg: dict) -> dict:
    root = tools["root"]
    env_paths = [root / "runtime" / "lib", root / "runtime" / "third_party" / "glog"]
    try:
        result = run_tool(
            [str(tools["benchmark"]), f"--modelFile={ms_path}"],
            env_paths, int(cfg["converter_timeout"]), cwd=ms_path.parent,
        )
    except PackError as exc:
        return {"status": "tool-error", "detail": exc.message, "lines": []}
    text = (result.stdout or "") + (result.stderr or "")
    fatal = [ln.strip() for ln in text.splitlines()
             if any(mark in ln for mark in BENCH_FATAL_MARKERS)]
    dynamic = [ln.strip() for ln in text.splitlines()
               if any(mark in ln for mark in BENCH_DYNAMIC_MARKERS)]
    if fatal:
        return {"status": "fatal", "detail": "; ".join(fatal[:3]), "lines": text.splitlines()}
    if dynamic:
        # 坑 c：动态 shape 的模型 benchmark 必然报这个，不算失败
        return {"status": "dynamic-ok", "detail": "; ".join(dynamic[:2]),
                "lines": text.splitlines()}
    return {"status": "ok", "detail": "", "lines": text.splitlines()}


# ---------------------------------------------------------------------------
# meta.json + tts/
# ---------------------------------------------------------------------------


def write_meta(model, cfg_json: dict, name: str, dst_dir: Path) -> dict:
    spec = model.spec
    data = cfg_json.get("data") or {}
    meta = {
        "engine": "vits-mobile/v1",
        "name": name,
        "sample_rate": int(spec.sample_rate),
        "hop_length": int(data["hop_length"]),
        "add_blank": bool(data.get("add_blank", False)),
        "n_speakers": int(spec.n_speakers),
        # 扁平结构：ArkTS 不做嵌套对象解析，speakers 用数组
        "speakers": [{"name": k, "id": v} for k, v in spec.speakers.items()],
        "symbols": list(spec.symbols),
        # 前端描述（相对 meta.json 所在目录）
        "g2p_type": "ja-kana-dict",
        "accent_dict": "tts/accent_dict.json",
        "kana_table": "tts/kana_phoneme.json",
        # 模型文件（相对 meta.json 所在目录）
        "model_text2dur": "text2dur.ms",
        "model_mel2wav": "mel2wav.ms",
        "duration_mode": "builtin",
    }
    dst_dir.mkdir(parents=True, exist_ok=True)
    path = dst_dir / "meta.json"
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    out(f"    {path}  ({len(meta['symbols'])} 符号 / {meta['n_speakers']} 说话人 / "
        f"{meta['sample_rate']}Hz / hop {meta['hop_length']} / add_blank={meta['add_blank']})")
    return meta


# 词表照抄 vits/scripts/export_accent_dict.py：这是「日语词典」，与具体模型无关
ACCENT_KANJI = [
    "指揮官", "準備", "任務", "完了", "天気", "今日", "明日", "昨日", "今", "少し",
    "作戦", "敵", "戦闘", "開始", "終了", "確認", "報告", "了解", "移動", "攻撃",
    "防御", "援護", "撤退", "前進", "状況", "異常", "正常", "成功", "失敗", "問題",
    "危険", "安全", "注意", "警戒", "発見", "発射", "人形", "銃", "弾", "修理",
    "整備", "仕事", "休憩", "睡眠", "食事", "傍", "側", "最初", "最後", "行",
    "来", "帰", "会", "大丈夫", "元気", "一緒", "本当", "世界", "時間", "自分",
    "私", "僕", "君", "彼", "彼女", "何", "誰", "どこ", "可愛い", "好き", "嫌い",
    "嬉しい", "悲しい", "楽しい", "怖い", "痛い", "寂しい", "嬉", "悲", "楽",
    "準備万端", "待機", "出撃", "帰還", "救護", "通信", "補給", "訓練", "演習",
    "目標", "指示", "命令", "返事", "気持", "気持ち", "笑顔", "涙", "声",
    "手", "目", "心", "頭", "体", "名前", "皆", "全部", "少し", "ちょっと",
    "初", "終", "始", "続", "勝", "負", "助", "守", "倒", "壊", "直",
    "待って", "待ってて", "言って", "見て", "来て", "行って", "知って", "思う",
    "言う", "見る", "食べる", "眠い", "疲れ", "頑張", "無事", "平気", "様子",
]
ACCENT_KANA = [
    "おはよう", "こんにちは", "こんばんは", "おやすみ", "ありがとう", "ごめん",
    "すみません", "ございます", "できました", "ください", "ましょう", "ですね",
    "ます", "です", "でした", "ません", "ました", "ている", "ていました",
    "また", "まだ", "もう", "そして", "だから", "けど", "から", "まで",
    "しきかん", "ですよ", "よね", "かな", "かなあ", "ねえ", "どう", "なに",
    "なん", "そう", "これ", "それ", "あれ", "ここ", "そこ", "あそこ",
    "なか", "うえ", "した", "まえ", "あと", "とき", "こと", "もの",
    "いま", "きょう", "あした", "きのう", "いつも", "ぜんぜん", "とても",
    # 台词里出现、无法由规则拼准的假名串（声调与整句不同，必须整词收录）
    "くすぐったい", "またね", "いい", "すこし", "ちょっと", "とても",
]

KANA_SEION = [
    ("あ", "a"), ("い", "i"), ("う", "u"), ("え", "e"), ("お", "o"),
    ("か", "ka"), ("き", "ki"), ("く", "ku"), ("け", "ke"), ("こ", "ko"),
    ("が", "ga"), ("ぎ", "gi"), ("ぐ", "gu"), ("げ", "ge"), ("ご", "go"),
    ("さ", "sa"), ("し", "shi"), ("す", "su"), ("せ", "se"), ("そ", "so"),
    ("ざ", "za"), ("じ", "ji"), ("ず", "zu"), ("ぜ", "ze"), ("ぞ", "zo"),
    ("た", "ta"), ("ち", "chi"), ("つ", "tsu"), ("て", "te"), ("と", "to"),
    ("だ", "da"), ("ぢ", "ji"), ("づ", "zu"), ("で", "de"), ("ど", "do"),
    ("な", "na"), ("に", "ni"), ("ぬ", "nu"), ("ね", "ne"), ("の", "no"),
    ("は", "ha"), ("ひ", "hi"), ("ふ", "fu"), ("へ", "he"), ("ほ", "ho"),
    ("ば", "ba"), ("び", "bi"), ("ぶ", "bu"), ("べ", "be"), ("ぼ", "bo"),
    ("ぱ", "pa"), ("ぴ", "pi"), ("ぷ", "pu"), ("ぺ", "pe"), ("ぽ", "po"),
    ("ま", "ma"), ("み", "mi"), ("む", "mu"), ("め", "me"), ("も", "mo"),
    ("や", "ya"), ("ゆ", "yu"), ("よ", "yo"),
    ("ら", "ra"), ("り", "ri"), ("る", "ru"), ("れ", "re"), ("ろ", "ro"),
    ("わ", "wa"), ("ゐ", "i"), ("ゑ", "e"), ("を", "o"),
    ("ん", "N"), ("っ", "Q"), ("ー", "-"),
]
KANA_YOUSETSU = [
    ("きゃ", "kya"), ("きゅ", "kyu"), ("きょ", "kyo"),
    ("ぎゃ", "gya"), ("ぎゅ", "gyu"), ("ぎょ", "gyo"),
    ("しゃ", "sha"), ("しゅ", "shu"), ("しょ", "sho"),
    ("じゃ", "ja"), ("じゅ", "ju"), ("じょ", "jo"),
    ("ちゃ", "cha"), ("ちゅ", "chu"), ("ちょ", "cho"),
    ("ぢゃ", "ja"), ("ぢゅ", "ju"), ("ぢょ", "jo"),
    ("にゃ", "nya"), ("にゅ", "nyu"), ("にょ", "nyo"),
    ("ひゃ", "hya"), ("ひゅ", "hyu"), ("ひょ", "hyo"),
    ("びゃ", "bya"), ("びゅ", "byu"), ("びょ", "byo"),
    ("ぴゃ", "pya"), ("ぴゅ", "pyu"), ("ぴょ", "pyo"),
    ("みゃ", "mya"), ("みゅ", "myu"), ("みょ", "myo"),
    ("りゃ", "rya"), ("りゅ", "ryu"), ("りょ", "ryo"),
]


def _gen_accent_dict() -> list:
    """词 → 带声调音素串（与 zh_ja_mixture_cleaners 的日语分支一致）。"""
    from text.japanese import japanese_to_romaji_with_accent  # 来自 vits/src

    def to_ipaseq(text: str) -> str:
        text = japanese_to_romaji_with_accent(text)
        return text.replace("ts", "ʦ").replace("u", "ɯ").replace("...", "…")

    entries, bad = [], 0
    # 同组重复词按组去重（照抄 export_accent_dict.py 的 dict 语义）
    groups: dict[str, dict[str, str]] = {"kanji": {}, "kana": {}}
    for group, words in (("kanji", ACCENT_KANJI), ("kana", ACCENT_KANA)):
        for word in words:
            seq = to_ipaseq(word)
            # 含汉字/空说明 pyopenjtalk 没识别出来，跳过（端侧另有汉字规则兜底）
            if not seq or any("\u4e00" <= ch <= "\u9fff" for ch in seq):
                bad += 1
                continue
            groups[group][word] = seq
    for group in ("kanji", "kana"):
        for word, seq in groups[group].items():
            entries.append({"w": word, "p": seq, "g": group})
    entries.sort(key=lambda item: -len(item["w"]))
    if bad:
        out(f"      跳过 {bad} 条（含汉字/空）")
    return entries


def _gen_kana_phoneme() -> list:
    """假名 → 音素映射（pyopenjtalk 的固定表，端侧拿不到 pyopenjtalk）。"""
    import re

    import pyopenjtalk

    pattern = re.compile(r"\-([^\+]*)\+")
    rows = []
    for kana, guess in KANA_YOUSETSU + KANA_SEION:
        phonemes = []
        try:
            labels = pyopenjtalk.extract_fullcontext(kana)
        except Exception:  # noqa: BLE001
            labels = []
        for label in labels:
            match = pattern.search(label)
            if not match:
                continue
            phoneme = match.group(1)
            if phoneme in ("sil", "pau"):
                continue
            phonemes.append(phoneme)
        rows.append({"kana": kana, "guess": guess, "phonemes": phonemes})
    return rows


def prepare_tts_assets(cfg: dict, args, dst_tts: Path) -> dict:
    """生成/复用 accent_dict.json 与 kana_phoneme.json。

    这两份是**日语前端数据**，与具体模型无关：
      * accent_dict.json 需要 vits/src 的 text.japanese（pyopenjtalk）→ 能自动生成
      * kana_phoneme.json 需要 pyopenjtalk → 能生成；没装就复用现成的
    都生成不出来时，去 cfg['tts_fallback_dirs'] 找现成的复用。
    """
    dst_tts.mkdir(parents=True, exist_ok=True)
    explicit = {
        "accent_dict.json": getattr(args, "accent_dict", None),
        "kana_phoneme.json": getattr(args, "kana_table", None),
    }
    generators = {
        "accent_dict.json": lambda: {"entries": _gen_accent_dict()},
        "kana_phoneme.json": _gen_kana_phoneme,
    }
    fallbacks = [Path(p) for p in cfg.get("tts_fallback_dirs") or []]
    result = {}
    for filename, generator in generators.items():
        dst = dst_tts / filename
        given = explicit.get(filename)
        if given:
            src = Path(given)
            if not src.is_file():
                raise PackError(f"--{('accent-dict' if 'accent' in filename else 'kana-table')} "
                                f"指向的文件不存在：{src}", "换成真实文件路径。")
            shutil.copyfile(src, dst)
            out(f"    tts/{filename} 来自命令行指定（{dst.stat().st_size} B）")
            result[filename] = "explicit"
            continue
        if dst.is_file() and not args.force_tts:
            out(f"    tts/{filename} 已存在（{dst.stat().st_size} B），跳过")
            result[filename] = "existing"
            continue
        try:
            data = generator()
            dst.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            count = len(data["entries"]) if isinstance(data, dict) else len(data)
            out(f"    tts/{filename} 已生成（{count} 条 / {dst.stat().st_size} B）")
            result[filename] = "generated"
            continue
        except Exception as exc:  # noqa: BLE001
            out(f"    ! 生成 tts/{filename} 失败：{type(exc).__name__}: {exc}")
            reason = f"{type(exc).__name__}: {exc}"
        for candidate_dir in fallbacks:
            src = candidate_dir / filename
            if src.is_file():
                shutil.copyfile(src, dst)
                out(f"    tts/{filename} 复用现成文件 {src}（{dst.stat().st_size} B）")
                result[filename] = f"reused:{src}"
                break
        else:
            opt = "--accent-dict" if filename == "accent_dict.json" else "--kana-table"
            raise PackError(
                f"拿不到 tts/{filename}（生成失败：{reason}）",
                f"三条路都堵住了：1) 装 pyopenjtalk（pip install pyopenjtalk）；"
                f"2) 用 {opt} 指定现成文件；"
                f"3) 在 config.json 的 tts_fallback_dirs 里放一个含该文件的目录。",
            )
    return result


# ---------------------------------------------------------------------------
# CardStudio 校验
# ---------------------------------------------------------------------------


def validate_with_cardstudio(cfg: dict, out_dir: Path, mode: str) -> dict:
    cli = Path(cfg["cardstudio_cli"])
    if not cli.is_file():
        out(f"    [跳过] 没找到 CardStudio CLI：{cli}")
        return {"skipped": True}
    python = cfg.get("python") or sys.executable
    if not Path(python).is_file():
        python = sys.executable
    cmd = [str(python), str(cli), "validate", str(out_dir), "--mode", mode]
    result = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                            cwd=str(cli.parent))
    text = (result.stdout or "") + (result.stderr or "")
    out(text.rstrip())
    errors = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("问题："):
            part = line.split("问题：", 1)[1]
            errors = int(part.split("错误", 1)[1].split("/")[0].strip())
    importable = False
    for line in text.splitlines():
        if "可导入" in line:
            importable = "可导入：是" in line
    return {
        "skipped": False,
        "returncode": result.returncode,
        "errors": errors,
        "importable": importable,
        "ok": result.returncode == 0,
    }


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="经典 VITS 模型（.pth + config）→ LiveTTS 角色卡语音包",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python build_voice_pack.py --model HK416 -o E:\\out\\hk416_voice\n"
            "  python build_voice_pack.py --pth G_latest.pth --config finetune_speaker.json "
            "--name MY -o E:\\out\\my\n"
        ),
    )
    src = parser.add_argument_group("输入（二选一）")
    src.add_argument("--model", help="registry.json 里的模型名（推荐）")
    src.add_argument("--pth", help="checkpoint 路径（.pth）")
    src.add_argument("--config", help="config 路径（finetune_speaker.json 等）")
    src.add_argument("--name", help="角色名，写进 meta.json；缺省用 registry 名 / pth 文件名")
    src.add_argument("--registry", help="registry.json 路径（默认取 config.json）")

    dst = parser.add_argument_group("输出")
    dst.add_argument("-o", "--output", required=True,
                     help="输出目录；默认在里面建 vits/（角色卡布局）")
    dst.add_argument("--layout", choices=("card", "flat"), default="card",
                     help="card=产出 <out>/vits/（默认，CardStudio 能校验）；"
                          "flat=直接放 <out>/ 下（只当语音包用）")
    dst.add_argument("--work", help="中间产物目录（ONNX 等，默认 converter/_work）")

    env = parser.add_argument_group("环境")
    env.add_argument("--converter-root", help="MindSpore Lite 根目录（含 tools/converter、runtime）")
    env.add_argument("--livetts-root", help="liveTTS 根目录（含 vits/src）")
    env.add_argument("--python", help="跑 CardStudio 的 python（默认当前解释器）")
    env.add_argument("--opset", type=int, help="ONNX opset（默认 17）")

    opt = parser.add_argument_group("行为")
    opt.add_argument("--text", help="导出用的测试文本（决定 torch 参考推理的内容）")
    opt.add_argument("--lang", help="测试文本语言（ja / zh / en / auto，默认 auto）")
    opt.add_argument("--speaker-sid", type=int, help="导出用示例说话人 id（默认 0）")
    opt.add_argument("--force", action="store_true", help="强制重导 ONNX + 重转 .ms")
    opt.add_argument("--force-tts", action="store_true", help="强制重新生成 tts/ 数据")
    opt.add_argument("--allow-risky-ops", action="store_true",
                     help="危险算子也继续（产物大概率是静音，仅供实验）")
    opt.add_argument("--allow-mismatch", action="store_true",
                     help="ONNX/torch 数值偏差过大也继续（仅供实验）")
    opt.add_argument("--no-benchmark", action="store_true", help="跳过 benchmark")
    opt.add_argument("--no-validate", action="store_true", help="跳过 CardStudio 校验")
    opt.add_argument("--converter-timeout", type=int, help="单次 converter 超时秒数（默认 1800）")
    opt.add_argument("--accent-dict", help="直接用现成的 accent_dict.json")
    opt.add_argument("--kana-table", help="直接用现成的 kana_phoneme.json")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    # IPA 音素（ʃ ʧ 等）在 cp936 控制台会炸，统一 UTF-8 输出
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    args = parse_args(argv)
    try:
        cfg = load_config(args)
        if args.opset:
            cfg["opset"] = args.opset
        if args.text:
            cfg["test_text"] = args.text
        if args.lang:
            cfg["lang"] = args.lang
        if args.speaker_sid is not None:
            cfg["speaker_sid"] = args.speaker_sid
        if args.converter_timeout:
            cfg["converter_timeout"] = args.converter_timeout

        out("=" * 66)
        out("VITS → LiveTTS 语音包 一键转换")
        out("=" * 66)
        out(f"  输出目录   {args.output}")
        out(f"  MSLite     {cfg['converter_root']}")
        out(f"  中间产物   {cfg['work_dir']}")

        total = 9
        if not args.no_validate:
            total += 1
        if not args.no_benchmark:
            total += 1
        steps = Steps(total)

        state: dict = {}

        with steps.do("解析输入（registry / pth+config）") as info:
            state["inputs"] = resolve_inputs(args, cfg)
            info["notes"].append(state["inputs"]["name"])

        with steps.do("加载模型（.pth，CPU）") as info:
            model = load_vits_model(state["inputs"], cfg)
            state["model"] = model
            info["notes"].append(
                f"{model.sample_rate}Hz / {len(model.spec.symbols)} 符号 / "
                f"{model.spec.n_speakers} 说话人"
            )

        work_root = Path(cfg["work_dir"]) / state["inputs"]["name"]
        work_root.mkdir(parents=True, exist_ok=True)
        work_onnx = work_root / "onnx"
        work_onnx.mkdir(parents=True, exist_ok=True)
        state["work_root"] = work_root

        with steps.do("导出两段 ONNX（text2dur / mel2wav）") as info:
            state["onnx"] = export_onnx(model, cfg, work_onnx, args.force)
            info["notes"].append("复用已有" if state["onnx"]["ref"]["reused"] else "新导出")

        with steps.do("算子审计 + 图改写") as info:
            state["audit"] = audit_and_rewrite(
                {"text2dur": state["onnx"]["text2dur"], "mel2wav": state["onnx"]["mel2wav"]},
                cfg, args.allow_risky_ops,
            )
            bad = sum(len(v["dangerous"]) for v in state["audit"].values())
            info["notes"].append("危险算子 无" if not bad else f"危险算子 {bad} 个（已放行）")

        with steps.do("数值对比（ONNX Runtime vs torch）") as info:
            state["errs"] = verify_numeric(
                state["onnx"], state["onnx"]["ref"], cfg, args.allow_mismatch
            )
            info["notes"].append(f"max rel_err={max(state['errs'][k] for k in ('m_p', 'logs_p', 'logw', 'audio')):.1e}")

        with steps.do("确认 MSLite 工具链") as info:
            state["tools"] = check_toolchain(cfg)
            info["notes"].append("converter_lite + benchmark 都在")

        out_dir = Path(args.output).resolve()
        voice_dir = out_dir / "vits" if args.layout == "card" else out_dir
        voice_dir.mkdir(parents=True, exist_ok=True)

        with steps.do("转 .ms（converter_lite）") as info:
            ms_a = convert_to_ms(state["tools"], state["onnx"]["text2dur"],
                                 voice_dir / "text2dur.ms", cfg, args.force)
            ms_c = convert_to_ms(state["tools"], state["onnx"]["mel2wav"],
                                 voice_dir / "mel2wav.ms", cfg, args.force)
            state["ms"] = {"text2dur": ms_a, "mel2wav": ms_c}
            info["notes"].append(
                f"text2dur {mb(ms_a['path'].stat().st_size)} / "
                f"mel2wav {mb(ms_c['path'].stat().st_size)}"
            )

        if not args.no_benchmark:
            with steps.do("benchmark 加载验证") as info:
                bench = {}
                for key, ms_file in state["ms"].items():
                    bench[key] = benchmark_ms(state["tools"], ms_file["path"], cfg)
                    status = bench[key]["status"]
                    if status == "fatal":
                        out(f"      ✗ {ms_file['path'].name}: {bench[key]['detail']}")
                    elif status == "dynamic-ok":
                        out(f"      ✓ {ms_file['path'].name}: 可加载；动态 shape 报错属正常"
                            f"（{bench[key]['detail']}）")
                    elif status == "tool-error":
                        out(f"      [warn] {ms_file['path'].name}: benchmark 跑不起来"
                            f"（{bench[key]['detail']}）")
                    else:
                        out(f"      ✓ {ms_file['path'].name}: benchmark 通过")
                state["bench"] = bench
                fatal = [k for k, v in bench.items() if v["status"] == "fatal"]
                if fatal:
                    raise PackError(
                        "benchmark 加载失败：" + "；".join(f"{k}: {bench[k]['detail']}" for k in fatal),
                        "converter 输出损坏，或 .ms 被占用/截断；删掉它加 --force 重转。",
                    )
                info["notes"].append("两个 .ms 都能被运行时加载")

        with steps.do("写 meta.json") as info:
            state["meta"] = write_meta(model, model.config, state["inputs"]["name"], voice_dir)
            info["notes"].append(state["inputs"]["name"])

        with steps.do("生成 tts/ 前端数据") as info:
            state["tts"] = prepare_tts_assets(cfg, args, voice_dir / "tts")
            info["notes"].append("、".join(state["tts"].values()))

        if not args.no_validate:
            with steps.do("CardStudio 校验") as info:
                state["validate"] = validate_with_cardstudio(cfg, out_dir, "dir")
                if state["validate"].get("skipped"):
                    info["notes"].append("跳过")
                else:
                    info["notes"].append(
                        f"错误 {state['validate']['errors']} / 可导入 "
                        f"{'是' if state['validate']['importable'] else '否'}"
                    )

        # ---------------- 产物清单 + 报告 ----------------
        files = sorted(voice_dir.rglob("*"))
        files = [p for p in files if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in files)
        out("")
        out("=" * 66)
        out(f"产物{('（' + str(voice_dir) + '）')}")
        out("=" * 66)
        for path in files:
            out(f"  {path.relative_to(voice_dir).as_posix():<28s} {mb(path.stat().st_size):>12s}")
        out(f"  {'合计':<28s} {mb(total_bytes):>12s}")

        # 卡片使用说明
        out("")
        out("下一步：把这个目录当角色卡素材目录用")
        out(f"  CardStudio：python cardstudio/cli.py validate \"{out_dir}\" --mode dir")
        out(f"                python cardstudio/cli.py pack \"{out_dir}\" -o out.lcard --id xxx --name 名字")

        report = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "input": {k: str(v) for k, v in state["inputs"].items()},
            "output_dir": str(out_dir),
            "voice_dir": str(voice_dir),
            "layout": args.layout,
            "meta": state["meta"],
            "files": [{"path": p.relative_to(voice_dir).as_posix(),
                       "bytes": p.stat().st_size} for p in files],
            "onnx_audit": {
                key: {"dangerous": value["dangerous"], "rewrites": value["rewrites"],
                      "op_count": len(value["ops"])}
                for key, value in state["audit"].items()
            },
            "numeric": {k: (float(v) if not isinstance(v, int) else v)
                        for k, v in state["errs"].items()},
            "ms_timings": {k: v["sec"] for k, v in state["ms"].items()},
            "benchmark": {k: v["status"] for k, v in state.get("bench", {}).items()},
            "steps": [{"title": r["title"], "sec": round(r["sec"], 2)} for r in steps.rows],
            "validate": state.get("validate"),
        }
        report_path = work_root / "build_report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        out("")
        out(steps.summary())
        out(f"报告：{report_path}")

        if state.get("validate") and not state["validate"].get("skipped"):
            if not state["validate"]["ok"]:
                out("\n✗ CardStudio 校验未通过（见上面的问题清单）")
                return 1
        return 0

    except PackError as exc:
        out("")
        out("=" * 66)
        out(f"✗ 失败：{exc.message}")
        if exc.hint:
            out("")
            out("怎么办：")
            for line in exc.hint.splitlines():
                out(f"  {line}")
        out("=" * 66)
        return 2
    except KeyboardInterrupt:
        out("\n已中断（已完成的 .ms / ONNX 会保留，重跑会自动跳过）")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
