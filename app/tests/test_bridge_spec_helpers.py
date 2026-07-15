# -*- coding: utf-8 -*-
"""bridge.js_api 中 render_* 相关工具函数的单测。

本轮重点：spec 反序列化 helper。不启动 pywebview / 队列 worker。
"""

from __future__ import annotations

import pytest

from app.bridge.js_api import (
    _dict_to_compress, _dict_to_crop, _dict_to_silence, _dict_to_watermark,
)
from app.ffmpeg_engine.spec import (
    CompressSpec, CropSpec, ImageWatermark, SilenceSpec, TextWatermark,
    WatermarkSpec,
)


# ------------------------------------------------------------
# _dict_to_crop
# ------------------------------------------------------------

def test_dict_to_crop_none_when_all_zero() -> None:
    assert _dict_to_crop(None) is None
    assert _dict_to_crop({}) is None
    assert _dict_to_crop({"head_seconds": 0, "tail_seconds": 0}) is None


def test_dict_to_crop_reads_head_tail_and_region() -> None:
    got = _dict_to_crop({
        "head_seconds": 2, "tail_seconds": 3,
        "region": [10, 20, 800, 600],
    })
    assert isinstance(got, CropSpec)
    assert got.head_seconds == 2 and got.tail_seconds == 3
    assert got.region == (10, 20, 800, 600)


# ------------------------------------------------------------
# _dict_to_silence
# ------------------------------------------------------------

def test_dict_to_silence_disabled_returns_none() -> None:
    assert _dict_to_silence({"enabled": False}) is None
    assert _dict_to_silence({}) is None


def test_dict_to_silence_enabled_returns_spec() -> None:
    got = _dict_to_silence({
        "enabled": True, "noise_db": -35, "duration_seconds": 2,
    })
    assert isinstance(got, SilenceSpec)
    assert got.noise_db == -35 and got.duration_seconds == 2
    assert got.ranges == []


# ------------------------------------------------------------
# _dict_to_watermark
# ------------------------------------------------------------

def test_dict_to_watermark_none_when_neither_image_nor_text() -> None:
    assert _dict_to_watermark(None, "") is None
    assert _dict_to_watermark({"image": None, "text": None}, "") is None
    # 图片没有 path -> 视为无图片
    assert _dict_to_watermark({"image": {"path": ""}, "text": None}, "") is None
    # 文字没有 text 内容 -> 视为无文字
    assert _dict_to_watermark({"image": None, "text": {"text": ""}}, "") is None


def test_dict_to_watermark_populates_image_and_text() -> None:
    got = _dict_to_watermark({
        "image": {
            "path": "logo.png", "position": "top_right",
            "scale": 0.3, "opacity": 0.5,
            "margin_x": 30, "margin_y": 40,
        },
        "text": {
            "text": "LC", "font_size": 40, "font_color": "yellow",
            "position": "top_left", "margin_x": 12, "margin_y": 8,
            "border_width": 3,
        },
    }, default_font="/fonts/msyh.ttc")
    assert isinstance(got, WatermarkSpec)
    assert isinstance(got.image, ImageWatermark)
    assert got.image.path == "logo.png"
    assert got.image.position == "top_right"
    assert got.image.scale == 0.3 and got.image.opacity == 0.5
    assert isinstance(got.text, TextWatermark)
    assert got.text.font_file == "/fonts/msyh.ttc"  # 默认字体自动回填
    assert got.text.border_width == 3


# ------------------------------------------------------------
# _dict_to_compress
# ------------------------------------------------------------

def test_dict_to_compress_disabled_returns_none() -> None:
    assert _dict_to_compress({"enabled": False}) is None


def test_dict_to_compress_defaults_to_enabled_true() -> None:
    # 注意：payload 为空 dict 会被 `not payload` 视为 falsy -> 返回 None，
    # 这符合前端 "整块压缩配置未启用" 的语义；显式 enabled=True 才进入构造。
    assert _dict_to_compress({}) is None
    got = _dict_to_compress({"enabled": True})
    assert isinstance(got, CompressSpec)
    assert got.mode == "crf" and got.crf_level == "balanced"
    assert got.prefer_hw is True


def test_dict_to_compress_target_size_mode() -> None:
    got = _dict_to_compress({
        "enabled": True, "mode": "target_size",
        "crf_level": "compact", "target_size_mb": 300, "audio_bitrate": 192,
        "prefer_hw": False,
    })
    assert got is not None
    assert got.mode == "target_size" and got.target_size_mb == 300
    assert got.audio_bitrate == 192 and got.prefer_hw is False
