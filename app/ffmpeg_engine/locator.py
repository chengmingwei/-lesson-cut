# -*- coding: utf-8 -*-
"""ffmpeg / ffprobe 二进制定位与版本自检。

按下列优先级查找：
1. 全局设置 ``ffmpeg.custom_path`` 指定的可执行文件所在目录；
2. 应用打包内置 ``vendor/ffmpeg/bin/`` 或冻结产物 ``_MEIPASS/ffmpeg/``；
3. 环境变量 ``PATH`` 中 ``ffmpeg.exe``。

首次定位成功后会通过 ``ffmpeg -version`` 做一次版本自检。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..utils.exceptions import FFmpegExecutionError, FFmpegNotFoundError
from ..utils.logger import get_logger
from ..utils.path_utils import get_app_root, get_resource_path

_LOG = get_logger("ffmpeg.locator")
_PROBE_TIMEOUT: float = 8.0


@dataclass(frozen=True)
class FFmpegBinaries:
    """已定位的 ffmpeg 二进制信息。

    :ivar ffmpeg:  ffmpeg.exe 绝对路径。
    :ivar ffprobe: ffprobe.exe 绝对路径。
    :ivar version: ``ffmpeg -version`` 首行版本信息。
    :ivar source:  定位来源标签（custom/bundled/path）。
    """

    ffmpeg: Path
    ffprobe: Path
    version: str
    source: str

    def to_dict(self) -> dict[str, str]:
        """转换成前端友好的字典。"""
        return {
            "ffmpeg": str(self.ffmpeg),
            "ffprobe": str(self.ffprobe),
            "version": self.version,
            "source": self.source,
        }


def _exe_name(base: str) -> str:
    """根据当前平台附加 ``.exe`` 后缀（Windows）。"""
    return f"{base}.exe" if sys.platform.startswith("win") else base


def _pair_exists(directory: Path) -> Optional[tuple[Path, Path]]:
    """在给定目录中查找 ffmpeg 与 ffprobe 双二进制，返回 (ffmpeg, ffprobe)。"""
    ffmpeg = directory / _exe_name("ffmpeg")
    ffprobe = directory / _exe_name("ffprobe")
    if ffmpeg.is_file() and ffprobe.is_file():
        return ffmpeg, ffprobe
    return None


def _bundled_candidates() -> list[Path]:
    """打包内置目录候选列表（考虑 _MEIPASS 与 onedir 运行目录）。"""
    candidates: list[Path] = [
        get_resource_path("ffmpeg"),
        get_resource_path("vendor", "ffmpeg", "bin"),
        get_app_root() / "vendor" / "ffmpeg" / "bin",
        get_app_root() / "ffmpeg",
    ]
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def _resolve_custom(custom_path: Optional[str]) -> Optional[tuple[Path, Path, str]]:
    """解析用户在设置里填写的自定义 ffmpeg 路径。

    支持传入 ffmpeg.exe 文件本身或其所在目录，均能定位到 ffprobe。
    """
    if not custom_path:
        return None
    p = Path(custom_path).expanduser()
    if p.is_file():
        pair = _pair_exists(p.parent)
    elif p.is_dir():
        pair = _pair_exists(p)
    else:
        _LOG.warning("[locator] 自定义路径不存在, path=%s", custom_path)
        return None
    if pair is None:
        _LOG.warning("[locator] 自定义路径下缺少 ffmpeg/ffprobe, path=%s", p)
        return None
    return pair[0], pair[1], "custom"


def _resolve_bundled() -> Optional[tuple[Path, Path, str]]:
    """从打包内置目录查找。"""
    for directory in _bundled_candidates():
        pair = _pair_exists(directory)
        if pair is not None:
            _LOG.info("[locator] 命中内置 ffmpeg, dir=%s", directory)
            return pair[0], pair[1], "bundled"
    return None


def _resolve_from_path() -> Optional[tuple[Path, Path, str]]:
    """通过 PATH 环境变量 ``shutil.which`` 查找。"""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        return Path(ffmpeg), Path(ffprobe), "path"
    return None


def _probe_version(ffmpeg_path: Path) -> str:
    """运行 ``ffmpeg -version`` 抓首行，作为版本自检。

    :raises FFmpegExecutionError: 执行失败或超时。
    """
    try:
        completed = subprocess.run(
            [str(ffmpeg_path), "-version"],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FFmpegExecutionError(
            "FFmpeg 版本检测失败",
            detail={"path": str(ffmpeg_path), "error": str(exc)},
        ) from exc
    if completed.returncode != 0:
        raise FFmpegExecutionError(
            "FFmpeg 版本检测返回非零",
            detail={
                "path": str(ffmpeg_path),
                "returncode": completed.returncode,
                "stderr": completed.stderr[:400],
            },
        )
    first_line = (completed.stdout or "").splitlines()[0] if completed.stdout else ""
    return first_line.strip() or "unknown"


def locate_ffmpeg(custom_path: Optional[str] = None) -> FFmpegBinaries:
    """按优先级定位 ffmpeg / ffprobe 并做一次版本自检。

    :param custom_path: 用户在设置里填写的自定义路径（可为 None）。
    :returns:           :class:`FFmpegBinaries` 定位结果。
    :raises FFmpegNotFoundError: 三条路径均未命中。
    :raises FFmpegExecutionError: 命中但版本自检失败。
    """
    resolvers = (
        lambda: _resolve_custom(custom_path),
        _resolve_bundled,
        _resolve_from_path,
    )
    for resolver in resolvers:
        hit = resolver()
        if hit is None:
            continue
        ffmpeg, ffprobe, source = hit
        version = _probe_version(ffmpeg)
        _LOG.info("[locator] ready, source=%s, version=%s", source, version)
        return FFmpegBinaries(ffmpeg=ffmpeg, ffprobe=ffprobe, version=version, source=source)
    raise FFmpegNotFoundError(
        "未找到 ffmpeg / ffprobe, 请在设置里指定路径或将二进制放置于 vendor/ffmpeg/bin/",
        detail={"searched": [str(p) for p in _bundled_candidates()]},
    )
