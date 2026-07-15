# -*- coding: utf-8 -*-
"""compress_builder：硬件加速压缩子模块（PRD 4.2.5）。

- 依据 ``hw_encoder`` 与 ``hw_enabled`` 决定 ``-c:v`` 使用硬件编码器或
  libx264 兜底；
- 支持两类模式：``crf``（画质优先）与 ``target_size``（体积硬限制），
  target_size 通过 ``目标码率(kbps) = 目标体积MB * 8192 / 时长 - 音频码率`` 计算；
- NVENC 使用 ``-rc vbr -multipass fullres`` 近似双 Pass，QSV/AMF 使用各自的
  码率控制预设；libx264 兜底采用 ``-preset veryfast -crf {映射档位}``。
- 音频统一 ``-c:a aac -b:a Nk``，末端补 ``-async 1`` 保证音画同步。
"""

from __future__ import annotations

from ..utils.exceptions import ValidationError
from ..utils.logger import get_logger
from .spec import CompressSpec

_LOG = get_logger("ffmpeg.compress")

# CRF 档位映射（libx264 / NVENC cq / QSV global_quality / AMF qp_i）
_CRF_TABLE: dict[str, dict[str, int]] = {
    "high":     {"libx264": 20, "nvenc_cq": 22, "qsv_gq": 22, "amf_qp": 22},
    "balanced": {"libx264": 23, "nvenc_cq": 26, "qsv_gq": 26, "amf_qp": 26},
    "compact":  {"libx264": 28, "nvenc_cq": 32, "qsv_gq": 32, "amf_qp": 32},
}
_KEY_AUDIO_KBPS_MIN: int = 32
_KEY_AUDIO_KBPS_MAX: int = 320


def _validate(spec: CompressSpec, duration: float) -> None:
    """校验 CompressSpec。"""
    if spec.crf_level not in _CRF_TABLE:
        raise ValidationError("画质档位不合法", detail={"crf_level": spec.crf_level})
    if spec.mode not in ("crf", "target_size"):
        raise ValidationError("压缩模式不合法", detail={"mode": spec.mode})
    if spec.mode == "target_size":
        if spec.target_size_mb <= 0 or spec.target_size_mb > 4096:
            raise ValidationError(
                "目标体积需在 (0, 4096] MB",
                detail={"target_size_mb": spec.target_size_mb},
            )
        if duration <= 0:
            raise ValidationError("素材时长必须 > 0 才能算目标码率", detail={"duration": duration})
    if spec.audio_bitrate < _KEY_AUDIO_KBPS_MIN or spec.audio_bitrate > _KEY_AUDIO_KBPS_MAX:
        raise ValidationError("音频码率越界", detail={"kbps": spec.audio_bitrate})


def calc_target_bitrate(
    target_size_mb: float, duration_seconds: float, audio_kbps: int,
) -> tuple[int, int, int]:
    """按 PRD 4.2.5.2 公式计算目标视频码率。

    :returns: ``(video_kbps, maxrate_kbps, bufsize_kbps)`` 三元组。
              video_kbps 若为负会被夹紧到 200 kbps 兜底。
    """
    if duration_seconds <= 0:
        raise ValidationError("时长必须 > 0", detail={"duration": duration_seconds})
    total_kbps = target_size_mb * 8192.0 / duration_seconds
    video_kbps = int(round(total_kbps - audio_kbps))
    if video_kbps < 200:
        _LOG.warning(
            "[compress] target bitrate too low, clamp to 200 kbps: raw=%s", video_kbps,
        )
        video_kbps = 200
    maxrate = int(round(video_kbps * 1.2))
    bufsize = int(round(video_kbps * 2))
    return video_kbps, maxrate, bufsize


def _pick_encoder(hw_encoder: str, hw_enabled: bool, prefer_hw: bool) -> str:
    """决定实际使用的 -c:v 编码器名。"""
    if hw_enabled and prefer_hw and hw_encoder:
        return hw_encoder
    return "libx264"


def _crf_args_for_encoder(encoder: str, level: str) -> list[str]:
    """按编码器输出 CRF/质量参数。"""
    table = _CRF_TABLE[level]
    if encoder == "libx264":
        return ["-preset", "veryfast", "-crf", str(table["libx264"])]
    if encoder == "h264_nvenc":
        return [
            "-preset", "p5", "-tune", "hq",
            "-rc", "vbr", "-cq", str(table["nvenc_cq"]),
            "-b:v", "0",
        ]
    if encoder == "h264_qsv":
        return [
            "-preset", "medium",
            "-global_quality", str(table["qsv_gq"]),
            "-look_ahead", "1",
        ]
    if encoder == "h264_amf":
        return [
            "-quality", "balanced",
            "-rc", "cqp",
            "-qp_i", str(table["amf_qp"]),
            "-qp_p", str(table["amf_qp"]),
        ]
    if encoder == "h264_videotoolbox":
        return ["-b:v", "0", "-q:v", str(table["libx264"])]
    return ["-preset", "veryfast", "-crf", str(table["libx264"])]


def _bitrate_args_for_encoder(
    encoder: str, video_kbps: int, maxrate: int, bufsize: int,
) -> list[str]:
    """按编码器输出目标码率相关的双 pass/vbr 参数。"""
    base = [
        "-b:v", f"{video_kbps}k",
        "-maxrate", f"{maxrate}k",
        "-bufsize", f"{bufsize}k",
    ]
    if encoder == "h264_nvenc":
        return base + ["-rc", "vbr", "-multipass", "fullres"]
    if encoder == "h264_qsv":
        return base + ["-look_ahead", "1"]
    if encoder == "h264_amf":
        return base + ["-rc", "vbr_peak"]
    if encoder == "libx264":
        return base + ["-preset", "veryfast"]
    return base


def build_encode_args(
    spec: CompressSpec, duration: float, hw_encoder: str, hw_enabled: bool,
) -> list[str]:
    """输出 ``-c:v ... -c:a ... -async 1`` 完整编码参数列表。

    :param spec:        CompressSpec 配置。
    :param duration:    素材绝对时长（target_size 模式需要）。
    :param hw_encoder:  hw_detector 探测到的首选硬件编码器名。
    :param hw_enabled:  用户全局硬件加速开关。
    :returns:           ffmpeg args 片段列表。
    :raises ValidationError: 参数非法。
    """
    _validate(spec, duration)
    encoder = _pick_encoder(hw_encoder, hw_enabled, spec.prefer_hw)
    args: list[str] = ["-c:v", encoder]
    if spec.mode == "crf":
        args.extend(_crf_args_for_encoder(encoder, spec.crf_level))
    else:
        v_kbps, maxrate, bufsize = calc_target_bitrate(
            spec.target_size_mb, duration, spec.audio_bitrate,
        )
        args.extend(_bitrate_args_for_encoder(encoder, v_kbps, maxrate, bufsize))
    args.extend([
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", f"{spec.audio_bitrate}k",
        "-movflags", "+faststart",
        "-async", "1",
    ])
    _LOG.info(
        "[compress] encoder=%s, mode=%s, level=%s, hw_enabled=%s",
        encoder, spec.mode, spec.crf_level, hw_enabled,
    )
    return args
