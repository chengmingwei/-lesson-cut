# -*- coding: utf-8 -*-
"""crop_builder：首尾时长裁剪 + 画面区域裁剪 filter 片段生成器。

严格遵守 PRD 4.2.2 的技术规格：
- 禁用 ``end-3`` 表达式；结束时刻由 ``duration - tail_seconds`` 明确算出。
- 首尾时间裁剪使用 ``select='not(between(t,0,head))'`` +
  ``select='not(between(t,to,duration))'``，音频同步使用 ``aselect``。
- 使用 ``setpts=PTS-STARTPTS`` / ``asetpts=PTS-STARTPTS`` 重置时间基。
"""

from __future__ import annotations

from ..utils.exceptions import ValidationError
from ..utils.logger import get_logger
from .spec import CropSpec

_LOG = get_logger("ffmpeg.crop")


def _validate(spec: CropSpec, duration: float) -> None:
    """校验裁剪参数不越界。

    :raises ValidationError: 参数越界或裁剪后长度不合法。
    """
    if spec.head_seconds < 0 or spec.tail_seconds < 0:
        raise ValidationError("裁剪时长必须 ≥ 0", detail={
            "head": spec.head_seconds, "tail": spec.tail_seconds,
        })
    if spec.head_seconds > 600 or spec.tail_seconds > 600:
        raise ValidationError("裁剪时长不得超过 600 秒", detail={
            "head": spec.head_seconds, "tail": spec.tail_seconds,
        })
    if duration <= 0:
        raise ValidationError("素材时长必须 > 0", detail={"duration": duration})
    if spec.head_seconds + spec.tail_seconds >= duration:
        raise ValidationError(
            "首尾裁剪总和不能覆盖整个素材",
            detail={"head": spec.head_seconds, "tail": spec.tail_seconds, "duration": duration},
        )
    if spec.region is not None:
        _validate_region(spec.region)


def _validate_region(region: tuple[int, int, int, int]) -> None:
    """校验区域裁剪矩形四元组。"""
    x, y, w, h = region
    if w <= 0 or h <= 0:
        raise ValidationError("区域裁剪宽高必须 > 0", detail={"w": w, "h": h})
    if x < 0 or y < 0:
        raise ValidationError("区域裁剪左上角坐标必须 ≥ 0", detail={"x": x, "y": y})


def _fmt_seconds(value: float) -> str:
    """将秒数格式化为 filter 表达式内的字符串（去尾零）。"""
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def build_region_crop(spec: CropSpec, in_v: str, out_v: str) -> str:
    """构造画面区域裁剪 filter 链，仅当 ``spec.region`` 非空时返回。

    :returns: 形如 ``[in]crop=w=W:h=H:x=X:y=Y[out]`` 的链条；无区域裁剪返回空串。
    """
    if spec.region is None:
        return ""
    x, y, w, h = spec.region
    return f"{in_v}crop=w={w}:h={h}:x={x}:y={y}{out_v}"


def build_time_trim_video(spec: CropSpec, duration: float, in_v: str, out_v: str) -> str:
    """构造首尾时间裁剪的视频链。

    :param duration: 素材绝对时长（秒）。
    :returns:        视频链条字符串。
    """
    head_expr = _fmt_seconds(spec.head_seconds) if spec.head_seconds > 0 else ""
    tail_start = duration - spec.tail_seconds
    filters: list[str] = []
    if head_expr:
        filters.append(f"select='not(between(t,0,{head_expr}))'")
    if spec.tail_seconds > 0:
        filters.append(
            f"select='not(between(t,{_fmt_seconds(tail_start)},{_fmt_seconds(duration)}))'"
        )
    filters.append("setpts=PTS-STARTPTS")
    return f"{in_v}{','.join(filters)}{out_v}"


def build_time_trim_audio(spec: CropSpec, duration: float, in_a: str, out_a: str) -> str:
    """构造首尾时间裁剪的音频链（与视频同步）。"""
    head_expr = _fmt_seconds(spec.head_seconds) if spec.head_seconds > 0 else ""
    tail_start = duration - spec.tail_seconds
    filters: list[str] = []
    if head_expr:
        filters.append(f"aselect='not(between(t,0,{head_expr}))'")
    if spec.tail_seconds > 0:
        filters.append(
            f"aselect='not(between(t,{_fmt_seconds(tail_start)},{_fmt_seconds(duration)}))'"
        )
    filters.append("asetpts=PTS-STARTPTS")
    return f"{in_a}{','.join(filters)}{out_a}"


def build_crop_chains(
    spec: CropSpec,
    duration: float,
    in_v: str,
    in_a: str,
    out_v: str,
    out_a: str,
    has_audio: bool,
) -> list[str]:
    """一次性生成裁剪需要的所有 filter 链。

    :param spec:      CropSpec 配置。
    :param duration:  素材绝对时长（秒）。
    :param in_v:      输入视频标签（如 ``[1:v]``）。
    :param in_a:      输入音频标签。
    :param out_v:     输出视频标签。
    :param out_a:     输出音频标签。
    :param has_audio: 是否含音轨。
    :returns:         多条 filter 链字符串列表。
    :raises ValidationError: 参数越界。
    """
    _validate(spec, duration)
    chains: list[str] = []
    if spec.region is not None and spec.has_time_trim:
        mid_v = "[cr_v]"
        chains.append(build_region_crop(spec, in_v, mid_v))
        chains.append(build_time_trim_video(spec, duration, mid_v, out_v))
    elif spec.region is not None:
        chains.append(build_region_crop(spec, in_v, out_v))
    elif spec.has_time_trim:
        chains.append(build_time_trim_video(spec, duration, in_v, out_v))
    if has_audio and spec.has_time_trim:
        chains.append(build_time_trim_audio(spec, duration, in_a, out_a))
    _LOG.debug("[crop] built %d chains, head=%s, tail=%s, region=%s",
               len(chains), spec.head_seconds, spec.tail_seconds, spec.region)
    return chains
