# -*- coding: utf-8 -*-
"""silence_builder：智能静音检测与切除 filter 生成器。

流程（PRD 4.2.2.2）：
1. 先用 ``ffmpeg -af silencedetect=noise=DBdB:d=DURATION -f null -`` 扫描 stderr，
   拿到 ``silence_start`` 与 ``silence_end`` 时间序列，两两配对得到静音区间列表。
2. 再把这批区间塞进 ``aselect``/``select`` 表达式作为排除区间，末端加
   ``setpts=PTS-STARTPTS``/``asetpts=PTS-STARTPTS`` 重置时间基。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from ..utils.exceptions import FFmpegExecutionError
from ..utils.logger import get_logger
from .spec import SilenceSpec

_LOG = get_logger("ffmpeg.silence")
_DETECT_TIMEOUT: float = 300.0  # 5 分钟兜底，对超长视频足够

_RE_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_RE_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


def _fmt(value: float) -> str:
    """秒数格式化，去除多余小数尾零。"""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _parse_stderr_ranges(stderr: str) -> list[tuple[float, float]]:
    """从 silencedetect stderr 中抽取静音区间对。

    silencedetect 会按顺序输出 ``silence_start`` 与 ``silence_end`` 事件，
    末尾若不匹配则丢弃残缺项以避免生成 (start, None) 半开区间。
    """
    starts = [float(m.group(1)) for m in _RE_START.finditer(stderr)]
    ends = [float(m.group(1)) for m in _RE_END.finditer(stderr)]
    pairs: list[tuple[float, float]] = []
    for start, end in zip(starts, ends):
        if end > start >= 0:
            pairs.append((round(start, 3), round(end, 3)))
    return pairs


def detect_silence(
    ffmpeg_path: Path,
    source: Path,
    noise_db: float,
    duration_seconds: float,
) -> list[tuple[float, float]]:
    """两阶段之首：调用 ffmpeg silencedetect 抓取所有静音区间。

    :param ffmpeg_path:      ffmpeg 可执行文件路径。
    :param source:           待扫描视频。
    :param noise_db:         静音阈值（默认 -30dB，负数）。
    :param duration_seconds: 静音持续时长阈值（秒）。
    :returns:                ``[(start, end), ...]`` 列表；无静音返回空列表。
    :raises FFmpegExecutionError: 调用失败或输出无法解析。
    """
    if not source.is_file():
        raise FFmpegExecutionError("待扫描文件不存在", detail={"source": str(source)})
    args = [
        str(ffmpeg_path),
        "-hide_banner",
        "-nostats",
        "-i", str(source),
        "-af", f"silencedetect=noise={noise_db}dB:d={duration_seconds}",
        "-f", "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            args, capture_output=True, text=True,
            timeout=_DETECT_TIMEOUT, check=False,
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegExecutionError(
            "silencedetect 调用失败", detail={"source": str(source), "error": str(exc)},
        ) from exc
    # silencedetect 走 -f null，ffmpeg 正常退出应为 0；非 0 记录 stderr 摘要
    if completed.returncode != 0:
        raise FFmpegExecutionError(
            "silencedetect 返回非零",
            detail={"returncode": completed.returncode, "stderr": completed.stderr[:400]},
        )
    ranges = _parse_stderr_ranges(completed.stderr or "")
    _LOG.info("[silence] detected %d ranges in %s", len(ranges), source.name)
    return ranges


def _build_expr(ranges: list[tuple[float, float]]) -> str:
    """把区间列表拼成 ``not(between(...))+not(between(...))`` 联合表达式。"""
    parts = [f"not(between(t,{_fmt(a)},{_fmt(b)}))" for a, b in ranges]
    return "*".join(parts)


def build_silence_chains(
    spec: SilenceSpec,
    in_v: str,
    in_a: str,
    out_v: str,
    out_a: str,
    has_audio: bool,
) -> list[str]:
    """把 detect_silence 的结果转化为主指令中的 aselect/select 链。

    - 视频侧 ``select``、音频侧 ``aselect`` 排除同样的区间，配合 setpts 重置时间基。
    - 无区间时返回空 list（调用方跳过静音链）。

    :returns: filter 链列表，可能为空。
    """
    if not spec.ranges:
        return []
    expr = _build_expr(spec.ranges)
    chains: list[str] = [
        f"{in_v}select='{expr}',setpts=PTS-STARTPTS{out_v}",
    ]
    if has_audio:
        chains.append(f"{in_a}aselect='{expr}',asetpts=PTS-STARTPTS{out_a}")
    _LOG.debug("[silence] built %d chains, ranges=%d", len(chains), len(spec.ranges))
    return chains
