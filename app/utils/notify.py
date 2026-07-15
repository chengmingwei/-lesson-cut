# -*- coding: utf-8 -*-
"""Windows 通知与提示音封装（PRD 4.1.3 / 4.3.1）。

设计要点：
- 系统 Toast 通过 :mod:`win10toast` 兜底到 ``winsound`` + 结构化日志；
- 提示音优先使用用户自定义 ``wav`` 路径，缺失或非法时回退系统默认；
- 所有网络/文件读写均在独立后台线程中完成，避免阻塞状态机。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Optional

from .logger import get_logger

_LOG = get_logger("utils.notify")


def play_sound(sound_file: Optional[str] = None, blocking: bool = False) -> None:
    """播放一次提示音。

    :param sound_file: 自定义 wav 文件全路径；None 或不存在时使用系统 SystemAsterisk。
    :param blocking:   True 表示阻塞到播放结束（一般不需要）。
    """
    if not sys.platform.startswith("win"):
        _LOG.debug("[notify] 非 Windows 平台跳过 play_sound")
        return
    try:
        import winsound  # type: ignore[import-not-found]
    except ImportError:
        _LOG.warning("[notify] winsound 不可用, 跳过播放")
        return
    flags = winsound.SND_FILENAME
    if not blocking:
        flags |= winsound.SND_ASYNC
    target = _resolve_sound_target(sound_file)
    if target is None:
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
        return
    try:
        winsound.PlaySound(str(target), flags)
        _LOG.info("[notify] 播放提示音, file=%s", target)
    except (RuntimeError, OSError) as exc:
        _LOG.warning("[notify] 播放失败, err=%s", exc)
        winsound.MessageBeep(winsound.MB_ICONASTERISK)


def _resolve_sound_target(sound_file: Optional[str]) -> Optional[Path]:
    """校验并返回可用的 wav 路径, 不可用返回 None。"""
    if not sound_file:
        return None
    path = Path(sound_file).expanduser()
    if not path.is_file():
        _LOG.warning("[notify] 提示音文件不存在, path=%s", sound_file)
        return None
    if path.suffix.lower() not in {".wav"}:
        _LOG.warning("[notify] 仅支持 wav 提示音, path=%s", sound_file)
        return None
    return path


def show_toast(title: str, message: str, duration: int = 4) -> None:
    """显示 Windows 系统 Toast（后台线程）。失败静默降级。

    :param title:    Toast 标题。
    :param message:  Toast 正文。
    :param duration: Toast 显示秒数（1-30）。
    """
    if not sys.platform.startswith("win"):
        _LOG.debug("[notify] 非 Windows 平台跳过 toast, title=%s", title)
        return
    dur = max(1, min(30, int(duration)))
    threading.Thread(
        target=_send_toast_worker, args=(title, message, dur),
        name="notify-toast", daemon=True,
    ).start()


def _send_toast_worker(title: str, message: str, duration: int) -> None:
    """后台线程内实际调用 win10toast, 依赖缺失时改用 msvcrt beep。"""
    try:
        from win10toast import ToastNotifier  # type: ignore[import-not-found]
    except ImportError:
        _LOG.info("[notify] win10toast 未安装, 仅记录 toast: %s | %s", title, message)
        return
    try:
        notifier = ToastNotifier()
        notifier.show_toast(
            title=title, msg=message, duration=duration, threaded=False,
        )
        _LOG.info("[notify] toast 已显示, title=%s", title)
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("[notify] toast 抛错, err=%s", exc)
