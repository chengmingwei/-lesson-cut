# -*- coding: utf-8 -*-
"""硬件加速能力探测。

通过 ``ffmpeg -hide_banner -encoders`` 抓取当前 ffmpeg 支持的编码器列表，
再依次探测 NVIDIA/Intel/AMD 平台的编码器是否可用；

同时通过 Windows WMIC / registry 侧信道读取显卡名称（可失败），
最终返回一个前端可用的硬件矩阵。
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ..utils.exceptions import FFmpegExecutionError
from ..utils.logger import get_logger

_LOG = get_logger("ffmpeg.hw")
_LIST_TIMEOUT: float = 8.0
_WMIC_TIMEOUT: float = 5.0
_PROBE_ENCODER_TIMEOUT: float = 10.0

# ffmpeg 编码器名称 -> (厂商标签, 中文说明)
_ENCODER_MAP: dict[str, tuple[str, str]] = {
    "h264_nvenc": ("nvidia", "NVIDIA NVENC 硬件编码"),
    "hevc_nvenc": ("nvidia", "NVIDIA NVENC HEVC 硬件编码"),
    "h264_qsv":   ("intel",  "Intel QuickSync 硬件编码"),
    "hevc_qsv":   ("intel",  "Intel QuickSync HEVC 硬件编码"),
    "h264_amf":   ("amd",    "AMD AMF 硬件编码"),
    "hevc_amf":   ("amd",    "AMD AMF HEVC 硬件编码"),
    "h264_videotoolbox": ("apple", "Apple VideoToolbox 硬件编码"),
}
_H264_PREFERENCE: tuple[str, ...] = (
    "h264_nvenc", "h264_qsv", "h264_amf", "h264_videotoolbox",
)


@dataclass(frozen=True)
class HardwareInfo:
    """硬件加速信息汇总。

    :ivar gpu_names:  探测到的显卡名字列表（可能为空）。
    :ivar encoders:   ffmpeg 支持且识别到的硬件编码器（如 h264_nvenc）。
    :ivar preferred:  单次渲染优先选用的 h264 硬件编码器（若无则为空串）。
    :ivar cpu_fallback: 是否可用 libx264 兜底编码器。
    :ivar description: 面向前端展示的中文摘要。
    """

    gpu_names: list[str] = field(default_factory=list)
    encoders: list[str] = field(default_factory=list)
    preferred: str = ""
    cpu_fallback: bool = False
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转换为前端友好字典。"""
        return {
            "gpu_names": list(self.gpu_names),
            "encoders": list(self.encoders),
            "preferred": self.preferred,
            "cpu_fallback": self.cpu_fallback,
            "description": self.description,
        }


def _run_ffmpeg_encoders(ffmpeg_path: Path) -> str:
    """执行 ``ffmpeg -hide_banner -encoders`` 并返回 stdout 文本。

    :raises FFmpegExecutionError: 命令执行失败或超时。
    """
    args = [str(ffmpeg_path), "-hide_banner", "-encoders"]
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=_LIST_TIMEOUT,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegExecutionError(
            "ffmpeg -encoders 调用失败", detail={"error": str(exc)},
        ) from exc
    if completed.returncode != 0:
        raise FFmpegExecutionError(
            "ffmpeg -encoders 返回非零",
            detail={"returncode": completed.returncode, "stderr": completed.stderr[:400]},
        )
    return completed.stdout or ""


def _parse_available_encoders(text: str) -> set[str]:
    """从 ffmpeg -encoders 输出中提取编码器名称集合。"""
    encoders: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        # 每行形如 "V..... h264_nvenc          NVIDIA NVENC H.264 encoder"
        if not stripped or stripped.startswith("---") or stripped.startswith("Encoders:"):
            continue
        if len(stripped) < 8 or stripped[0] not in {"V", "A", "S"}:
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            encoders.add(parts[1])
    return encoders


def _select_preferred(encoders: set[str]) -> str:
    """按 NVENC → QSV → AMF → VideoToolbox 优先级选定 h264 编码器。"""
    for candidate in _H264_PREFERENCE:
        if candidate in encoders:
            return candidate
    return ""


def _probe_encoder_usable(ffmpeg_path: Path, encoder: str) -> bool:
    """实际运行一帧 nullsrc 测试硬件编码器能否正常初始化。

    ffmpeg -encoders 列表包含的硬件编码器只说明编译时启用，不代表运行时驱动/
    运行库（如 nvcuda.dll）存在。在远程桌面、无 GPU 环境中很容易发生。
    本函数以 lavfi color 源 + 单帧输出到 null muxer 方式快速验证。
    """
    args = [
        str(ffmpeg_path), "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=black:s=64x64:r=1",
        "-frames:v", "1", "-c:v", encoder, "-f", "null", "-",
    ]
    try:
        completed = subprocess.run(
            args,
            capture_output=True, text=True,
            timeout=_PROBE_ENCODER_TIMEOUT,
            check=False,
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _LOG.warning("[hw] probe encoder %s failed to run: %s", encoder, exc)
        return False
    if completed.returncode == 0:
        return True
    _LOG.info(
        "[hw] encoder %s not usable (rc=%s), stderr=%s",
        encoder, completed.returncode, (completed.stderr or "").strip()[:200],
    )
    return False


def _select_working_encoder(ffmpeg_path: Path, encoders: set[str]) -> str:
    """按优先级逐个实际运行探测，返回首个真正可用的 h264 硬件编码器。"""
    for candidate in _H264_PREFERENCE:
        if candidate not in encoders:
            continue
        if _probe_encoder_usable(ffmpeg_path, candidate):
            _LOG.info("[hw] encoder %s verified usable", candidate)
            return candidate
    return ""


def _query_gpu_names_windows() -> list[str]:
    """在 Windows 上通过 wmic 抓取显卡名称。失败返回空列表。"""
    if not sys.platform.startswith("win"):
        return []
    args = ["wmic", "path", "win32_VideoController", "get", "Name"]
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=_WMIC_TIMEOUT,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _LOG.debug("[hw] wmic 未能执行, error=%s", exc)
        return []
    if completed.returncode != 0:
        _LOG.debug("[hw] wmic 返回非零, rc=%d", completed.returncode)
        return []
    lines = [ln.strip() for ln in (completed.stdout or "").splitlines() if ln.strip()]
    # 第一行通常是 "Name"，之后为具体值
    return [ln for ln in lines if ln.lower() != "name"]


def _classify_vendor_from_name(name: str) -> Optional[str]:
    """根据显卡名字近似识别厂商标签。"""
    upper = name.upper()
    if "NVIDIA" in upper or re.search(r"\bGEFORCE\b|\bRTX\b|\bGTX\b|\bQUADRO\b", upper):
        return "nvidia"
    if "AMD" in upper or "RADEON" in upper or "RX " in upper:
        return "amd"
    if "INTEL" in upper or "UHD" in upper or "IRIS" in upper or "ARC" in upper:
        return "intel"
    return None


def _build_description(gpu_names: list[str], preferred: str) -> str:
    """构造面向前端的中文描述。"""
    if preferred and preferred in _ENCODER_MAP:
        label = _ENCODER_MAP[preferred][1]
    elif preferred:
        label = preferred
    else:
        label = "未检测到硬件编码器，将使用 CPU 编码"
    if gpu_names:
        return f"{gpu_names[0]} · {label}"
    return label


def detect_hardware(ffmpeg_path: Path) -> HardwareInfo:
    """探测硬件加速能力（编码器与显卡名字）。

    :param ffmpeg_path: ffmpeg 可执行文件路径。
    :returns:           :class:`HardwareInfo`。
    :raises FFmpegExecutionError: 无法运行 ffmpeg 时抛出。
    """
    raw = _run_ffmpeg_encoders(ffmpeg_path)
    encoders = _parse_available_encoders(raw)
    hw_encoders = sorted(e for e in encoders if e in _ENCODER_MAP)
    preferred = _select_working_encoder(ffmpeg_path, encoders)
    gpu_names = _query_gpu_names_windows()
    info = HardwareInfo(
        gpu_names=gpu_names,
        encoders=hw_encoders,
        preferred=preferred,
        cpu_fallback="libx264" in encoders,
        description=_build_description(gpu_names, preferred),
    )
    _LOG.info(
        "[hw] detected, preferred=%s, hw_encoders=%s, gpu=%s",
        info.preferred, info.encoders, gpu_names[:2],
    )
    return info
