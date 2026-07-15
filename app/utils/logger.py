# -*- coding: utf-8 -*-
"""结构化日志封装。

设计目标：
- 一个入口 :func:`get_logger` 拿到带命名空间的 logger；
- 首次调用 :func:`init_logging` 时装配控制台 + 轮转文件双 handler；
- 关键分支通过 ``logger.info`` / ``logger.warning`` 打印带上下文的键值。

注意事项：
- Windows 控制台默认 GBK，务必使用 UTF-8 stream，避免中文 mojibake。
- 打包（PyInstaller）后 stdout 可能被替换为 None，需要判空。
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import Optional

_INITIALIZED: bool = False
_ROOT_NAME: str = "lessoncut"


def _build_console_handler(level: int) -> logging.Handler:
    """构造控制台 handler，强制 UTF-8 输出并对无 stdout 场景进行兜底。

    :param level: 日志级别（logging.DEBUG/INFO/...）。
    :returns:     配置完成的 ``logging.StreamHandler``。
    """
    stream = sys.stdout if sys.stdout is not None else open(os.devnull, "w", encoding="utf-8")
    try:
        # Python 3.7+ TextIOWrapper 支持 reconfigure，兜底 GBK
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
    handler = logging.StreamHandler(stream)
    handler.setLevel(level)
    handler.setFormatter(_build_formatter())
    return handler


def _build_file_handler(log_dir: Path, level: int) -> logging.Handler:
    """构造轮转文件 handler，按大小切分并保留最近若干份。

    :param log_dir: 日志目录，不存在则创建。
    :param level:   日志级别。
    :returns:       配置完成的 ``RotatingFileHandler``。
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "lessoncut.log"
    handler = logging.handlers.RotatingFileHandler(
        filename=str(log_path),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(_build_formatter())
    return handler


def _build_formatter() -> logging.Formatter:
    """构造统一的日志格式化器。

    :returns: 带时间戳 / 级别 / logger 名 / 线程 / 消息的 ``Formatter``。
    """
    fmt = "%(asctime)s | %(levelname)-5s | %(name)s | %(threadName)s | %(message)s"
    return logging.Formatter(fmt=fmt, datefmt="%Y-%m-%d %H:%M:%S")


def init_logging(log_dir: Optional[Path] = None, level: int = logging.INFO) -> None:
    """初始化根 logger。幂等：重复调用只装配一次。

    :param log_dir: 文件日志目录。None 时仅装配控制台 handler。
    :param level:   全局日志级别。
    :returns:       无。
    :raises OSError: 创建日志目录或文件失败时抛出（调用方决定是否降级）。
    """
    global _INITIALIZED
    if _INITIALIZED:
        return
    root = logging.getLogger(_ROOT_NAME)
    root.setLevel(level)
    root.propagate = False
    # 清理可能残留的 handler（例如热重载场景）
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(_build_console_handler(level))
    if log_dir is not None:
        root.addHandler(_build_file_handler(log_dir, level))
    _INITIALIZED = True
    root.info("[logger] 初始化完成, level=%s, log_dir=%s", logging.getLevelName(level), log_dir)


def get_logger(name: str) -> logging.Logger:
    """获取带 ``lessoncut.`` 前缀的子 logger。

    :param name: 子 logger 名字（例如 ``obs.ws_client``）。
    :returns:    ``logging.Logger`` 实例。
    """
    if not name:
        return logging.getLogger(_ROOT_NAME)
    return logging.getLogger(f"{_ROOT_NAME}.{name}")
