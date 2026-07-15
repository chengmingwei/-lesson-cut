# -*- coding: utf-8 -*-
"""FFmpeg 单次渲染引擎 spec 数据类。

统一描述一次渲染任务所需的所有参数：源文件 / 裁剪 / 静音切除 / 片头片尾合成 /
水印叠加 / 硬件加速压缩 / 输出信息。任何字段允许 ``None`` 表示该子模块关闭。

数据类都是 ``frozen=False``，方便构造后由静音探测阶段回填 ``ranges``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional


# ------------------------------------------------------------
# 子 spec：裁剪 / 静音 / 合成 / 水印 / 压缩
# ------------------------------------------------------------

@dataclass
class CropSpec:
    """裁剪子模块参数（PRD 4.2.2）。

    :ivar head_seconds:  开头裁剪秒数（0~600）。
    :ivar tail_seconds:  结尾裁剪秒数（0~600）。
    :ivar region:        画面区域裁剪 (x, y, w, h)，为 ``None`` 表示不做区域裁剪。
    """

    head_seconds: float = 0.0
    tail_seconds: float = 0.0
    region: Optional[tuple[int, int, int, int]] = None

    @property
    def has_time_trim(self) -> bool:
        """是否需要首尾时间裁剪。"""
        return self.head_seconds > 0 or self.tail_seconds > 0


@dataclass
class SilenceSpec:
    """智能静音切除参数（PRD 4.2.2）。

    :ivar noise_db:          静音判定分贝（默认 -30dB）。
    :ivar duration_seconds:  连续静音多少秒才切除（默认 3s）。
    :ivar ranges:            由 ``detect_silence`` 回填的静音时间段列表。
    """

    noise_db: float = -30.0
    duration_seconds: float = 3.0
    ranges: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class ComposeSpec:
    """片头/片尾合成参数（PRD 4.2.3）。

    :ivar intro_path:         片头视频路径。
    :ivar outro_path:         片尾视频路径。
    :ivar transition:         转场类型 ``fade`` / ``cut``。
    :ivar transition_seconds: 转场时长（0.5/1/1.5 秒）。
    :ivar target_width:       统一分辨率宽。
    :ivar target_height:      统一分辨率高。
    :ivar target_fps:         统一帧率。
    :ivar intro_duration:     片头绝对时长（由 probe 回填）。
    :ivar outro_duration:     片尾绝对时长（由 probe 回填）。
    """

    intro_path: str = ""
    outro_path: str = ""
    transition: Literal["fade", "cut"] = "fade"
    transition_seconds: float = 1.0
    target_width: int = 1920
    target_height: int = 1080
    target_fps: float = 30.0
    intro_duration: float = 0.0
    outro_duration: float = 0.0


@dataclass
class ImageWatermark:
    """图片水印参数。"""

    path: str
    opacity: float = 0.8         # 0.0 ~ 1.0
    scale: float = 0.4           # 相对原图缩放
    position: str = "bottom_right"  # 九宫格 key
    margin_x: int = 20
    margin_y: int = 20


@dataclass
class TextWatermark:
    """文字水印参数（PRD 4.2.4，强制描边）。"""

    text: str
    font_file: str = ""
    font_size: int = 24
    font_color: str = "white"
    position: str = "bottom_left"
    margin_x: int = 20
    margin_y: int = 20
    border_width: int = 2
    border_color: str = "black"


@dataclass
class WatermarkSpec:
    """水印叠加子模块参数。"""

    image: Optional[ImageWatermark] = None
    text: Optional[TextWatermark] = None


@dataclass
class CompressSpec:
    """压缩子模块参数（PRD 4.2.5）。

    :ivar mode:            ``crf`` / ``target_size``。
    :ivar crf_level:       ``high`` / ``balanced`` / ``compact``。
    :ivar target_size_mb:  目标体积（MB），target_size 模式必填。
    :ivar audio_bitrate:   音频 AAC 码率（kbps），默认 128。
    :ivar prefer_hw:       是否优先使用硬件编码。
    """

    mode: Literal["crf", "target_size"] = "crf"
    crf_level: Literal["high", "balanced", "compact"] = "balanced"
    target_size_mb: float = 0.0
    audio_bitrate: int = 128
    prefer_hw: bool = True


# ------------------------------------------------------------
# 顶层 RenderSpec
# ------------------------------------------------------------

@dataclass
class RenderSpec:
    """一次单次渲染任务的顶层描述。

    :ivar source_path:  原始录制文件绝对路径（Filter 图中通常为 input 0，无 compose）
                        或 input 1（有 compose 时 input 0=intro）。
    :ivar output_path:  最终产物路径。
    :ivar duration:     source 绝对时长（秒）。
    :ivar width/height: source 视频分辨率。
    :ivar fps:          source 视频帧率。
    :ivar has_audio:    source 是否含音轨。
    :ivar crop/silence/compose/watermark/compress: 五大子模块开关。
    :ivar hw_encoder:   已探测到的硬件编码器（如 ``h264_nvenc``），空表示无硬件加速。
    :ivar hw_enabled:   用户全局开关是否开启了硬件加速。
    :ivar font_file:    drawtext 使用的字体路径。
    """

    source_path: str
    output_path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    crop: Optional[CropSpec] = None
    silence: Optional[SilenceSpec] = None
    compose: Optional[ComposeSpec] = None
    watermark: Optional[WatermarkSpec] = None
    compress: Optional[CompressSpec] = None
    hw_encoder: str = ""
    hw_enabled: bool = True
    font_file: str = ""

    def compose_active(self) -> bool:
        """是否需要片头片尾合成。"""
        return bool(
            self.compose and (self.compose.intro_path or self.compose.outro_path)
        )

    def to_dict(self) -> dict[str, Any]:
        """转为前端友好字典（调试展示用，不用于序列化持久化）。"""
        def _dc(obj: Any) -> Any:
            if obj is None:
                return None
            if hasattr(obj, "__dict__"):
                return {k: _dc(v) for k, v in obj.__dict__.items()}
            return obj

        return {
            "source_path": self.source_path,
            "output_path": self.output_path,
            "duration": self.duration,
            "width": self.width, "height": self.height, "fps": self.fps,
            "has_audio": self.has_audio,
            "crop": _dc(self.crop),
            "silence": _dc(self.silence),
            "compose": _dc(self.compose),
            "watermark": _dc(self.watermark),
            "compress": _dc(self.compress),
            "hw_encoder": self.hw_encoder,
            "hw_enabled": self.hw_enabled,
        }
