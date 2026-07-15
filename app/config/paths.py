# -*- coding: utf-8 -*-
"""运行时路径常量与工厂。

在 Windows 上：
- 配置目录：``%APPDATA%/LessonCut``
- 日志目录：``%LOCALAPPDATA%/LessonCut/logs``
- 输出根目录默认：``用户视频库/LessonCut``

在非 Windows 平台（例如开发者 CI 上）会回退到用户目录下的隐藏文件夹，保证测试可运行。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..utils.logger import get_logger
from ..utils.path_utils import ensure_dir

_LOG = get_logger("config.paths")

_APP_NAME: str = "LessonCut"


@dataclass(frozen=True)
class AppPaths:
    """应用运行期使用的关键目录集合（只读）。

    :ivar config_dir:  配置文件所在目录（``settings.json`` 等）。
    :ivar log_dir:     日志目录。
    :ivar cache_dir:   缓存/中间产物目录。
    :ivar default_output_dir: 默认成品视频输出目录。
    :ivar temp_dir:    渲染流水线临时文件目录。
    """

    config_dir: Path
    log_dir: Path
    cache_dir: Path
    default_output_dir: Path
    temp_dir: Path

    @property
    def settings_file(self) -> Path:
        """settings.json 的完整路径。"""
        return self.config_dir / "settings.json"


def _windows_appdata() -> Path:
    """获取 Windows ``%APPDATA%`` 目录，未定义则回退到 ``~/AppData/Roaming``。"""
    value = os.environ.get("APPDATA")
    if value:
        return Path(value)
    return Path.home() / "AppData" / "Roaming"


def _windows_local_appdata() -> Path:
    """获取 Windows ``%LOCALAPPDATA%`` 目录。"""
    value = os.environ.get("LOCALAPPDATA")
    if value:
        return Path(value)
    return Path.home() / "AppData" / "Local"


def _windows_videos_dir() -> Path:
    """获取当前用户 Videos 目录（近似），退化到 ``~/Videos``。"""
    userprofile = os.environ.get("USERPROFILE")
    if userprofile:
        candidate = Path(userprofile) / "Videos"
        if candidate.exists():
            return candidate
    return Path.home() / "Videos"


def _build_windows_paths() -> AppPaths:
    """在 Windows 平台上构造 AppPaths。"""
    config = _windows_appdata() / _APP_NAME
    logs = _windows_local_appdata() / _APP_NAME / "logs"
    cache = _windows_local_appdata() / _APP_NAME / "cache"
    output = _windows_videos_dir() / _APP_NAME
    temp = _windows_local_appdata() / _APP_NAME / "tmp"
    return AppPaths(config, logs, cache, output, temp)


def _build_fallback_paths() -> AppPaths:
    """非 Windows 环境（开发者 CI）的兜底路径。"""
    home = Path.home() / f".{_APP_NAME.lower()}"
    return AppPaths(
        config_dir=home,
        log_dir=home / "logs",
        cache_dir=home / "cache",
        default_output_dir=home / "output",
        temp_dir=home / "tmp",
    )


@lru_cache(maxsize=1)
def get_app_paths() -> AppPaths:
    """返回应用运行期路径集合，首次调用会创建所有目录。

    :returns:  :class:`AppPaths` 实例。
    :raises OSError: 目录创建失败时抛出。
    """
    if sys.platform.startswith("win"):
        paths = _build_windows_paths()
    else:
        paths = _build_fallback_paths()
    for directory in (paths.config_dir, paths.log_dir, paths.cache_dir,
                      paths.default_output_dir, paths.temp_dir):
        ensure_dir(directory)
    _LOG.info(
        "[paths] ready, config=%s, log=%s, output=%s",
        paths.config_dir, paths.log_dir, paths.default_output_dir,
    )
    return paths
