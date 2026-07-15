# -*- coding: utf-8 -*-
"""watermark_builder：图片水印 + 文字水印 filter 生成器（PRD 4.2.4）。

- 图片水印：``scale=iw*S:ih*S,format=rgba,colorchannelmixer=aa=OPACITY``，
  再 ``overlay=x:y`` 叠加到主画面，位置支持九宫格预设。
- 文字水印：``drawtext`` 使用中文字体，强制 ``borderw=2:bordercolor=black``
  开启描边，避免复杂背景下模糊。
- 水印链的输入是上游合成/静音/裁剪后的画面标签，输出为最终画面标签。
"""

from __future__ import annotations

from ..utils.exceptions import ValidationError
from ..utils.logger import get_logger
from .spec import ImageWatermark, TextWatermark, WatermarkSpec

_LOG = get_logger("ffmpeg.watermark")

# 九宫格位置 → overlay/drawtext 表达式
_POSITION_XY: dict[str, tuple[str, str]] = {
    "top_left":      ("{mx}",           "{my}"),
    "top_center":    ("(W-w)/2",        "{my}"),
    "top_right":     ("W-w-{mx}",       "{my}"),
    "middle_left":   ("{mx}",           "(H-h)/2"),
    "middle_center": ("(W-w)/2",        "(H-h)/2"),
    "middle_right":  ("W-w-{mx}",       "(H-h)/2"),
    "bottom_left":   ("{mx}",           "H-h-{my}"),
    "bottom_center": ("(W-w)/2",        "H-h-{my}"),
    "bottom_right":  ("W-w-{mx}",       "H-h-{my}"),
}
_TEXT_POSITION_XY: dict[str, tuple[str, str]] = {
    "top_left":      ("{mx}",         "{my}"),
    "top_center":    ("(w-text_w)/2", "{my}"),
    "top_right":     ("w-text_w-{mx}", "{my}"),
    "middle_left":   ("{mx}",         "(h-text_h)/2"),
    "middle_center": ("(w-text_w)/2", "(h-text_h)/2"),
    "middle_right":  ("w-text_w-{mx}", "(h-text_h)/2"),
    "bottom_left":   ("{mx}",         "h-text_h-{my}"),
    "bottom_center": ("(w-text_w)/2", "h-text_h-{my}"),
    "bottom_right":  ("w-text_w-{mx}", "h-text_h-{my}"),
}


def _pos_for_overlay(pos: str, mx: int, my: int) -> tuple[str, str]:
    """获取 overlay 使用的 x/y 表达式。"""
    tmpl = _POSITION_XY.get(pos)
    if tmpl is None:
        raise ValidationError("水印位置不合法", detail={"pos": pos})
    return tmpl[0].format(mx=mx, my=my), tmpl[1].format(mx=mx, my=my)


def _pos_for_text(pos: str, mx: int, my: int) -> tuple[str, str]:
    """获取 drawtext 使用的 x/y 表达式。"""
    tmpl = _TEXT_POSITION_XY.get(pos)
    if tmpl is None:
        raise ValidationError("水印位置不合法", detail={"pos": pos})
    return tmpl[0].format(mx=mx, my=my), tmpl[1].format(mx=mx, my=my)


def _validate_image(mark: ImageWatermark) -> None:
    """校验图片水印参数。"""
    if not mark.path:
        raise ValidationError("图片水印路径不能为空")
    if mark.scale < 0.1 or mark.scale > 2.0:
        raise ValidationError("图片水印缩放需在 0.1~2.0", detail={"scale": mark.scale})
    if mark.opacity < 0.0 or mark.opacity > 1.0:
        raise ValidationError("图片水印透明度需在 0.0~1.0", detail={"opacity": mark.opacity})


def _validate_text(mark: TextWatermark) -> None:
    """校验文字水印参数。"""
    if not mark.text:
        raise ValidationError("文字水印内容不能为空")
    if mark.font_size <= 0:
        raise ValidationError("字号必须 > 0", detail={"size": mark.font_size})


def build_image_watermark_chain(
    mark: ImageWatermark, image_input_v: str, prepared_out: str,
) -> str:
    """构造图片水印预处理链（缩放 + 透明度）。

    :param image_input_v:  形如 ``[3:v]`` 的图片输入。
    :param prepared_out:   预处理后输出标签，如 ``[wm]``。
    """
    _validate_image(mark)
    return (
        f"{image_input_v}scale=iw*{mark.scale}:ih*{mark.scale},"
        f"format=rgba,colorchannelmixer=aa={mark.opacity}{prepared_out}"
    )


def build_overlay_chain(
    mark: ImageWatermark, base_v: str, prepared_wm: str, out_v: str,
) -> str:
    """构造 overlay 叠加链。"""
    x, y = _pos_for_overlay(mark.position, mark.margin_x, mark.margin_y)
    return f"{base_v}{prepared_wm}overlay=x={x}:y={y}{out_v}"


def _escape_drawtext(text: str) -> str:
    """转义 drawtext 中的特殊字符（`\\`、`:`、`'`）。"""
    return (
        text.replace("\\", "\\\\")
            .replace(":", r"\:")
            .replace("'", r"\'")
    )


def build_text_watermark_chain(
    mark: TextWatermark, base_v: str, out_v: str,
) -> str:
    """构造 drawtext 文字水印链（强制描边）。"""
    _validate_text(mark)
    x, y = _pos_for_text(mark.position, mark.margin_x, mark.margin_y)
    escaped = _escape_drawtext(mark.text)
    params = [
        f"text='{escaped}'",
        f"fontsize={mark.font_size}",
        f"fontcolor={mark.font_color}",
        f"borderw={max(mark.border_width, 1)}",
        f"bordercolor={mark.border_color}",
        f"x={x}",
        f"y={y}",
    ]
    if mark.font_file:
        safe_path = mark.font_file.replace("\\", "/").replace(":", r"\:")
        params.insert(1, f"fontfile='{safe_path}'")
    return f"{base_v}drawtext={':'.join(params)}{out_v}"


def build_watermark_chains(
    spec: WatermarkSpec,
    base_v: str,
    final_v: str,
    image_input_v: str,
    default_font: str,
) -> list[str]:
    """一次性生成水印相关的所有 filter 链。

    先图片水印（若有）再文字水印（若有）。若都启用，则中间使用 ``[wm_v1]`` 衔接。

    :param spec:           WatermarkSpec 配置。
    :param base_v:         上游画面标签（如 ``[v_out2]``）。
    :param final_v:        最终输出画面标签（如 ``[final_v]``）。
    :param image_input_v:  图片输入标签（水印图片映射进主指令后的 ``[N:v]``）。
    :param default_font:   TextWatermark 未配置字体时的默认字体路径。
    """
    if spec.image is None and spec.text is None:
        return []
    chains: list[str] = []
    cur = base_v
    if spec.image is not None:
        chains.append(build_image_watermark_chain(spec.image, image_input_v, "[wm]"))
        next_v = "[wm_v]" if spec.text is not None else final_v
        chains.append(build_overlay_chain(spec.image, cur, "[wm]", next_v))
        cur = next_v
    if spec.text is not None:
        mark = spec.text
        if not mark.font_file and default_font:
            mark = TextWatermark(**{**mark.__dict__, "font_file": default_font})
        chains.append(build_text_watermark_chain(mark, cur, final_v))
    _LOG.debug("[watermark] chains=%d, has_image=%s, has_text=%s",
               len(chains), spec.image is not None, spec.text is not None)
    return chains
