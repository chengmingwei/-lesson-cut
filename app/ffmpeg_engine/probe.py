# -*- coding: utf-8 -*-
"""ffprobe 元信息解析。

通过 ``ffprobe -v error -print_format json -show_streams -show_format`` 抓取媒体元信息，
提炼出流水线需要的关键字段：绝对时长 / 视频分辨率 / 帧率 / 音频存在标记等。
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..utils.exceptions import FFmpegExecutionError
from ..utils.logger import get_logger

_LOG = get_logger("ffmpeg.probe")
_PROBE_TIMEOUT: float = 20.0


@dataclass(frozen=True)
class MediaInfo:
    """媒体元信息（只关注流水线所需字段）。

    :ivar path:        源文件绝对路径。
    :ivar duration:    绝对时长(秒)。
    :ivar width:       视频宽（无视频时为 0）。
    :ivar height:      视频高。
    :ivar fps:         帧率（近似浮点值）。
    :ivar has_audio:   是否包含音频流。
    :ivar has_video:   是否包含视频流。
    :ivar video_codec: 视频编码名（如 h264），无则空串。
    :ivar audio_codec: 音频编码名（如 aac），无则空串。
    :ivar bitrate:     整体码率(bps)，取不到时为 0。
    """

    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    has_video: bool
    video_codec: str
    audio_codec: str
    bitrate: int

    def to_dict(self) -> dict[str, Any]:
        """转为前端友好字典。"""
        return {
            "path": self.path,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "has_audio": self.has_audio,
            "has_video": self.has_video,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "bitrate": self.bitrate,
        }


def _run_ffprobe(ffprobe_path: Path, source: Path) -> dict[str, Any]:
    """调用 ffprobe 并解析 JSON。

    :raises FFmpegExecutionError: 执行失败 / 超时 / 输出非 JSON。
    """
    if not source.is_file():
        raise FFmpegExecutionError(
            "待探测文件不存在", detail={"source": str(source)},
        )
    args = [
        str(ffprobe_path),
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(source),
    ]
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegExecutionError(
            "ffprobe 调用失败", detail={"source": str(source), "error": str(exc)},
        ) from exc
    if completed.returncode != 0:
        raise FFmpegExecutionError(
            "ffprobe 返回非零", detail={
                "source": str(source),
                "returncode": completed.returncode,
                "stderr": completed.stderr[:400],
            },
        )
    try:
        return json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegExecutionError(
            "ffprobe 输出解析失败", detail={"source": str(source), "error": str(exc)},
        ) from exc


def _parse_fps(raw_rate: Optional[str]) -> float:
    """解析 ``r_frame_rate`` / ``avg_frame_rate`` 的分数字符串到浮点值。"""
    if not raw_rate or raw_rate == "0/0":
        return 0.0
    if "/" not in raw_rate:
        try:
            return float(raw_rate)
        except ValueError:
            return 0.0
    num, den = raw_rate.split("/", 1)
    try:
        n, d = float(num), float(den)
    except ValueError:
        return 0.0
    if d <= 0:
        return 0.0
    return round(n / d, 3)


def _extract_video_stream(streams: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """从流列表中挑出第一路视频流。"""
    for stream in streams:
        if stream.get("codec_type") == "video":
            return stream
    return None


def _extract_audio_stream(streams: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """从流列表中挑出第一路音频流。"""
    for stream in streams:
        if stream.get("codec_type") == "audio":
            return stream
    return None


def _duration_from_payload(payload: dict[str, Any]) -> float:
    """按优先级从 format / stream 中提取 duration(秒)。"""
    fmt = payload.get("format") or {}
    if fmt.get("duration"):
        try:
            return float(fmt["duration"])
        except (TypeError, ValueError):
            pass
    for stream in payload.get("streams") or []:
        if stream.get("duration"):
            try:
                return float(stream["duration"])
            except (TypeError, ValueError):
                continue
    return 0.0


def _bitrate_from_payload(payload: dict[str, Any]) -> int:
    """从 ``format.bit_rate`` 中取整体码率(bps)。"""
    fmt = payload.get("format") or {}
    raw = fmt.get("bit_rate")
    if raw is None:
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def probe_media(ffprobe_path: Path | str, source: Path | str) -> MediaInfo:
    """探测媒体元信息并归一化。

    :param ffprobe_path: ffprobe 可执行文件路径（来自 :class:`FFmpegBinaries`）。
    :param source:       待探测文件绝对路径。
    :returns:            :class:`MediaInfo` 实例。
    :raises FFmpegExecutionError: 执行失败或输出损坏。
    """
    ffprobe_path = Path(ffprobe_path) if not isinstance(ffprobe_path, Path) else ffprobe_path
    source = Path(source) if not isinstance(source, Path) else source
    payload = _run_ffprobe(ffprobe_path, source)
    streams: list[dict[str, Any]] = payload.get("streams") or []
    video = _extract_video_stream(streams)
    audio = _extract_audio_stream(streams)
    width = int((video or {}).get("width") or 0)
    height = int((video or {}).get("height") or 0)
    fps = _parse_fps((video or {}).get("avg_frame_rate") or (video or {}).get("r_frame_rate"))
    info = MediaInfo(
        path=str(source),
        duration=_duration_from_payload(payload),
        width=width,
        height=height,
        fps=fps,
        has_audio=audio is not None,
        has_video=video is not None,
        video_codec=str((video or {}).get("codec_name") or ""),
        audio_codec=str((audio or {}).get("codec_name") or ""),
        bitrate=_bitrate_from_payload(payload),
    )
    _LOG.info(
        "[probe] ok, path=%s, dur=%.3fs, %dx%d@%.2f, va=(%s,%s)",
        info.path, info.duration, info.width, info.height, info.fps,
        info.has_video, info.has_audio,
    )
    return info
