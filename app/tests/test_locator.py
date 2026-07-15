# -*- coding: utf-8 -*-
"""locator.py 单元测试。

用 monkeypatch 构造三种发现路径（custom / bundled / path），覆盖：
- 自定义路径命中；
- 内置目录命中；
- PATH 命中；
- 全部落空抛 FFmpegNotFoundError；
- 命中但版本自检失败抛 FFmpegExecutionError。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.ffmpeg_engine import locator as loc
from app.utils.exceptions import FFmpegExecutionError, FFmpegNotFoundError


def _touch_pair(directory: Path) -> tuple[Path, Path]:
    """在 directory 下建立 ffmpeg/ffprobe 空文件, 返回两者路径。"""
    directory.mkdir(parents=True, exist_ok=True)
    ext = ".exe" if sys.platform.startswith("win") else ""
    ffmpeg = directory / f"ffmpeg{ext}"
    ffprobe = directory / f"ffprobe{ext}"
    ffmpeg.write_bytes(b"")
    ffprobe.write_bytes(b"")
    return ffmpeg, ffprobe


@pytest.fixture()
def mock_version(monkeypatch):
    """Mock subprocess.run 让 ffmpeg -version 返回一个稳定字符串。"""

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0] if args else [],
            returncode=0,
            stdout="ffmpeg version test-1.2.3 built with fake\nlibavcodec 60\n",
            stderr="",
        )

    monkeypatch.setattr(loc.subprocess, "run", fake_run)


def test_custom_path_hit(tmp_path, monkeypatch, mock_version):
    """自定义路径下有一对 ffmpeg / ffprobe 时应优先命中。"""
    _touch_pair(tmp_path / "bin")
    # 其他两条路径故意失效
    monkeypatch.setattr(loc, "_bundled_candidates", lambda: [tmp_path / "not_exist"])
    monkeypatch.setattr(loc.shutil, "which", lambda _: None)

    result = loc.locate_ffmpeg(str(tmp_path / "bin"))
    assert result.source == "custom"
    assert result.ffmpeg.name.startswith("ffmpeg")
    assert result.ffprobe.name.startswith("ffprobe")
    assert "ffmpeg version" in result.version


def test_bundled_hit(tmp_path, monkeypatch, mock_version):
    """未提供自定义路径, 应命中打包内置目录。"""
    _touch_pair(tmp_path / "bundled")
    monkeypatch.setattr(loc, "_bundled_candidates", lambda: [tmp_path / "bundled"])
    monkeypatch.setattr(loc.shutil, "which", lambda _: None)

    result = loc.locate_ffmpeg(None)
    assert result.source == "bundled"


def test_path_hit(tmp_path, monkeypatch, mock_version):
    """内置也没有时, 回退到 PATH 环境变量。"""
    ffmpeg, ffprobe = _touch_pair(tmp_path / "on_path")
    monkeypatch.setattr(loc, "_bundled_candidates", lambda: [tmp_path / "nope"])

    def fake_which(name: str):
        return str(ffmpeg if "ffmpeg" in name else ffprobe)

    monkeypatch.setattr(loc.shutil, "which", fake_which)
    result = loc.locate_ffmpeg("")  # 空字符串等价 None
    assert result.source == "path"


def test_not_found_raises(tmp_path, monkeypatch):
    """三条路径均落空应抛出 FFmpegNotFoundError。"""
    monkeypatch.setattr(loc, "_bundled_candidates", lambda: [tmp_path / "nope"])
    monkeypatch.setattr(loc.shutil, "which", lambda _: None)
    with pytest.raises(FFmpegNotFoundError):
        loc.locate_ffmpeg(None)


def test_probe_failure_raises(tmp_path, monkeypatch):
    """命中但 ffmpeg -version 返回非零, 应抛 FFmpegExecutionError。"""
    _touch_pair(tmp_path / "bin")
    monkeypatch.setattr(loc, "_bundled_candidates", lambda: [tmp_path / "bin"])

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args=args, returncode=2, stdout="", stderr="boom")

    monkeypatch.setattr(loc.subprocess, "run", fake_run)
    with pytest.raises(FFmpegExecutionError):
        loc.locate_ffmpeg(None)
