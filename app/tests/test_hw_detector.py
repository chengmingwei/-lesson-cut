# -*- coding: utf-8 -*-
"""hw_detector.py 单元测试。

通过 monkeypatch 桩 :func:`subprocess.run` 输出, 覆盖四种硬件矩阵：
- NVENC 可用；
- QSV 可用；
- AMF 可用；
- 纯 CPU (仅 libx264)。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.ffmpeg_engine import hw_detector as hw


ENCODER_HEADER = (
    "Encoders:\n"
    " V..... = Video\n"
    " A..... = Audio\n"
    " S..... = Subtitle\n"
    " . = General-purpose\n"
    " ------\n"
)


def _make_encoders(names: list[str]) -> str:
    """构造 ffmpeg -encoders 的 stdout 文本。"""
    lines = [ENCODER_HEADER]
    for name in names:
        lines.append(f" V..... {name}          fake description")
    return "\n".join(lines) + "\n"


@pytest.fixture()
def stub_wmic(monkeypatch):
    """在非 Windows 平台上也返回稳定的 GPU 名字。"""
    monkeypatch.setattr(hw, "_query_gpu_names_windows", lambda: ["Fake GPU 1"])


def _patch_encoders(monkeypatch, encoder_names: list[str]) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0] if args else [],
            returncode=0,
            stdout=_make_encoders(encoder_names),
            stderr="",
        )

    monkeypatch.setattr(hw.subprocess, "run", fake_run)


def test_nvenc_detected(monkeypatch, stub_wmic):
    _patch_encoders(monkeypatch, ["libx264", "h264_nvenc", "hevc_nvenc"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.preferred == "h264_nvenc"
    assert "h264_nvenc" in info.encoders
    assert info.cpu_fallback is True
    assert info.description  # 非空


def test_qsv_detected(monkeypatch, stub_wmic):
    _patch_encoders(monkeypatch, ["libx264", "h264_qsv"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.preferred == "h264_qsv"
    assert info.encoders == ["h264_qsv"]


def test_amf_detected(monkeypatch, stub_wmic):
    _patch_encoders(monkeypatch, ["libx264", "h264_amf", "hevc_amf"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.preferred == "h264_amf"
    assert set(info.encoders) == {"h264_amf", "hevc_amf"}


def test_cpu_only(monkeypatch, stub_wmic):
    _patch_encoders(monkeypatch, ["libx264"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.preferred == ""
    assert info.encoders == []
    assert info.cpu_fallback is True
    assert "CPU" in info.description


def test_no_libx264_reports_no_cpu_fallback(monkeypatch, stub_wmic):
    _patch_encoders(monkeypatch, ["h264_nvenc"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.cpu_fallback is False


def test_subprocess_failure_raises(monkeypatch):
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args=args, returncode=1, stdout="", stderr="err")

    monkeypatch.setattr(hw.subprocess, "run", fake_run)
    from app.utils.exceptions import FFmpegExecutionError
    with pytest.raises(FFmpegExecutionError):
        hw.detect_hardware(Path("ffmpeg.exe"))


def test_priority_order(monkeypatch, stub_wmic):
    """NVENC 与 QSV 同时存在时应优先 NVENC。"""
    _patch_encoders(monkeypatch, ["h264_nvenc", "h264_qsv", "h264_amf"])
    info = hw.detect_hardware(Path("ffmpeg.exe"))
    assert info.preferred == "h264_nvenc"


def test_classify_vendor():
    assert hw._classify_vendor_from_name("NVIDIA GeForce RTX 4070") == "nvidia"
    assert hw._classify_vendor_from_name("AMD Radeon RX 7900 XT") == "amd"
    assert hw._classify_vendor_from_name("Intel UHD Graphics 630") == "intel"
    assert hw._classify_vendor_from_name("Some Unknown VGA") is None
