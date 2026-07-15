# -*- coding: utf-8 -*-
"""FFmpeg 单次渲染引擎子包。

阶段 1 提供基础能力：
- ``locator``     ffmpeg / ffprobe 二进制定位与版本自检
- ``probe``       ffprobe 元信息解析
- ``hw_detector`` 硬件加速能力探测

阶段 3 提供 Single-Pass Filtergraph 全套：
- ``spec``            RenderSpec / CropSpec / SilenceSpec / ComposeSpec /
                      WatermarkSpec / CompressSpec 数据类
- ``crop_builder``    首尾 + 画幅裁剪
- ``silence_builder`` silencedetect 两阶段扫描 + aselect/select
- ``compose_builder`` 片头/片尾 xfade 动态 offset + 参数对齐
- ``watermark_builder`` overlay + drawtext 描边
- ``compress_builder`` CRF 档位 + 目标体积 + 硬件编码器
- ``filter_builder``  filtergraph 组装
- ``command_assembler`` 单次渲染指令合并
- ``task/queue/runner/rollback`` 运行时（串行队列 + 低优先级子进程）
"""

from .command_assembler import AssembledCommand, assemble
from .compose_builder import build_compose_chains, calc_offsets
from .compress_builder import build_encode_args, calc_target_bitrate
from .crop_builder import build_crop_chains
from .filter_builder import FilterGraph, LabelAllocator
from .hw_detector import HardwareInfo, detect_hardware
from .locator import FFmpegBinaries, locate_ffmpeg
from .probe import MediaInfo, probe_media
from .queue import RenderQueue
from .rollback import cleanup_tmp, promote_tmp
from .runner import RunnerCancelled, run_task
from .silence_builder import build_silence_chains, detect_silence
from .spec import (
    ComposeSpec, CompressSpec, CropSpec, ImageWatermark, RenderSpec,
    SilenceSpec, TextWatermark, WatermarkSpec,
)
from .task import RenderTask, TaskStatus, build_task
from .watermark_builder import build_watermark_chains

__all__ = [
    "FFmpegBinaries", "locate_ffmpeg",
    "MediaInfo", "probe_media",
    "HardwareInfo", "detect_hardware",
    "FilterGraph", "LabelAllocator",
    "CropSpec", "SilenceSpec", "ComposeSpec", "WatermarkSpec",
    "CompressSpec", "ImageWatermark", "TextWatermark", "RenderSpec",
    "build_crop_chains", "build_silence_chains", "detect_silence",
    "build_compose_chains", "calc_offsets",
    "build_watermark_chains",
    "build_encode_args", "calc_target_bitrate",
    "AssembledCommand", "assemble",
    "RenderTask", "TaskStatus", "build_task",
    "RenderQueue", "RunnerCancelled", "run_task",
    "cleanup_tmp", "promote_tmp",
]
