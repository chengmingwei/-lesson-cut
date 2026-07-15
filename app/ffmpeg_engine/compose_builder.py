# -*- coding: utf-8 -*-
"""compose_builder：片头/正片/片尾 xfade 合成 filter 生成器。

严格遵守 PRD 4.2.3：
- ``xfade`` 的 ``offset`` 由 Python 根据素材绝对时长动态计算，禁止写死：
  * 片头→正片融合点 offset = intro_duration - transition
  * 正片→片尾融合点 offset = intro_duration + main_net_duration - transition
- 全部输入先做 ``scale=W:H:force_original_aspect_ratio=decrease,
  pad=W:H:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=FPS`` 参数对齐。
- 音频侧使用 ``acrossfade`` 或 ``concat=n=..:v=0:a=1`` 完成拼接。
"""

from __future__ import annotations

from ..utils.exceptions import ValidationError
from ..utils.logger import get_logger
from .spec import ComposeSpec

_LOG = get_logger("ffmpeg.compose")


def _validate(spec: ComposeSpec, main_net_duration: float) -> None:
    """校验 ComposeSpec 与净时长的兼容性。"""
    if spec.transition_seconds < 0:
        raise ValidationError("转场时长必须 ≥ 0", detail={"t": spec.transition_seconds})
    if spec.target_width <= 0 or spec.target_height <= 0:
        raise ValidationError("目标分辨率必须 > 0", detail={
            "w": spec.target_width, "h": spec.target_height,
        })
    if spec.target_fps <= 0:
        raise ValidationError("目标帧率必须 > 0", detail={"fps": spec.target_fps})
    if main_net_duration <= 0:
        raise ValidationError("正片净时长必须 > 0", detail={"main": main_net_duration})
    if spec.intro_path and spec.intro_duration <= spec.transition_seconds:
        raise ValidationError(
            "片头时长必须大于转场时长",
            detail={"intro": spec.intro_duration, "t": spec.transition_seconds},
        )
    if spec.outro_path and spec.outro_duration <= spec.transition_seconds:
        raise ValidationError(
            "片尾时长必须大于转场时长",
            detail={"outro": spec.outro_duration, "t": spec.transition_seconds},
        )


def _fmt(value: float) -> str:
    """秒数格式化。"""
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def build_align(spec: ComposeSpec, in_stream: str, out_stream: str) -> str:
    """构造统一参数对齐的 scale+pad+setsar+fps filter 链。

    :param in_stream:  输入视频标签（如 ``[0:v]``）。
    :param out_stream: 输出视频标签。
    """
    w, h, fps = spec.target_width, spec.target_height, spec.target_fps
    filters = [
        f"scale={w}:{h}:force_original_aspect_ratio=decrease",
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
        "setsar=1",
        f"fps={_fmt(fps)}",
    ]
    return f"{in_stream}{','.join(filters)}{out_stream}"


def calc_offsets(spec: ComposeSpec, main_net_duration: float) -> tuple[float, float]:
    """计算 xfade 两个融合点的 offset。

    :returns: ``(intro_to_main_offset, main_to_outro_offset)``；
              未启用片头/片尾时对应位置返回 -1 表示不使用。
    """
    intro_off = -1.0
    outro_off = -1.0
    if spec.intro_path:
        intro_off = round(spec.intro_duration - spec.transition_seconds, 3)
    if spec.outro_path:
        base = spec.intro_duration if spec.intro_path else 0.0
        outro_off = round(base + main_net_duration - spec.transition_seconds, 3)
    return intro_off, outro_off


def build_xfade_chain(
    left_in: str, right_in: str, out_label: str,
    transition: str, duration: float, offset: float,
) -> str:
    """构造一次 xfade 融合链。

    :param left_in:    左侧输入视频标签。
    :param right_in:   右侧输入视频标签。
    :param out_label:  输出视频标签。
    :param transition: 转场类型（``fade`` / 硬切时不使用此函数）。
    :param duration:   转场时长（秒）。
    :param offset:     融合起始偏移（秒）。
    """
    return (
        f"{left_in}{right_in}"
        f"xfade=transition={transition}:duration={_fmt(duration)}:offset={_fmt(offset)}"
        f"{out_label}"
    )


def build_audio_concat(
    parts: list[str], out_a: str,
) -> str:
    """构造音频 concat 链（简单拼接不做交叉淡入淡出，保证时长对齐）。"""
    if len(parts) < 2:
        raise ValidationError("音频拼接至少 2 段", detail={"got": len(parts)})
    joined = "".join(parts)
    return f"{joined}concat=n={len(parts)}:v=0:a=1{out_a}"


def build_compose_chains(
    spec: ComposeSpec,
    main_net_duration: float,
    main_v_label: str,
    main_a_label: str,
    intro_v_input: str,
    intro_a_input: str,
    outro_v_input: str,
    outro_a_input: str,
    final_v_label: str,
    final_a_label: str,
    has_audio: bool,
) -> list[str]:
    """构造完整合成 filter 链集合。

    输入标签均为已在整个图里存在的 ``[X:v]/[X:a]`` 形式；主流的 main_v_label
    应当是上游裁剪/静音链的输出，例如 ``[main_v]``。

    :returns: filter 链列表。
    """
    _validate(spec, main_net_duration)
    chains: list[str] = []
    intro_off, outro_off = calc_offsets(spec, main_net_duration)
    intro_v_aligned = "[intro_v]"
    main_v_aligned = "[cmp_main_v]"
    outro_v_aligned = "[outro_v]"
    if spec.intro_path:
        chains.append(build_align(spec, intro_v_input, intro_v_aligned))
    chains.append(build_align(spec, main_v_label, main_v_aligned))
    if spec.outro_path:
        chains.append(build_align(spec, outro_v_input, outro_v_aligned))
    # 视频融合
    cur = main_v_aligned
    if spec.intro_path:
        mid = "[cmp_v1]" if spec.outro_path else final_v_label
        chains.append(build_xfade_chain(
            intro_v_aligned, main_v_aligned, mid,
            spec.transition, spec.transition_seconds, intro_off,
        ))
        cur = mid
    if spec.outro_path:
        chains.append(build_xfade_chain(
            cur, outro_v_aligned, final_v_label,
            spec.transition, spec.transition_seconds, outro_off,
        ))
    if has_audio:
        chains.append(_compose_audio(
            spec, main_a_label, intro_a_input, outro_a_input, final_a_label,
        ))
    _LOG.debug(
        "[compose] chains=%d, intro_off=%s, outro_off=%s",
        len(chains), intro_off, outro_off,
    )
    return chains


def _compose_audio(
    spec: ComposeSpec,
    main_a: str,
    intro_a: str,
    outro_a: str,
    out_a: str,
) -> str:
    """把 intro/main/outro 三段音频按存在与否拼接到 out_a。"""
    parts: list[str] = []
    if spec.intro_path:
        parts.append(intro_a)
    parts.append(main_a)
    if spec.outro_path:
        parts.append(outro_a)
    if len(parts) == 1:
        return f"{parts[0]}anull{out_a}"
    return build_audio_concat(parts, out_a)
