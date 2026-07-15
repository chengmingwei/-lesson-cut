# -*- coding: utf-8 -*-
"""rollback：失败清理临时文件（PRD 4.2.1、7.1）。

单次渲染引擎在成功后才会把 ``.tmp.mp4`` 通过 ``os.replace`` 转成最终成品；
任何路径的失败/取消都需要通过本模块清理 ``.tmp`` 残留，且绝不动原始素材。
"""

from __future__ import annotations

import os
from pathlib import Path

from ..utils.logger import get_logger

_LOG = get_logger("ffmpeg.rollback")


def cleanup_tmp(tmp_path: str) -> bool:
    """删除 tmp 文件；不存在时静默返回 False。

    :param tmp_path: 由 :func:`assemble` 计算得到的 ``.tmp.mp4`` 路径。
    :returns:        是否发生了实际删除。
    """
    if not tmp_path:
        return False
    p = Path(tmp_path)
    if not p.exists():
        return False
    try:
        os.unlink(str(p))
        _LOG.info("[rollback] deleted tmp file: %s", p)
        return True
    except OSError as exc:
        _LOG.warning("[rollback] tmp cleanup failed, path=%s, error=%s", p, exc)
        return False


def promote_tmp(tmp_path: str, final_path: str) -> None:
    """把 tmp 文件原子替换为 final 文件。

    :raises OSError: 替换失败。
    """
    Path(final_path).parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp_path, final_path)
    _LOG.info("[rollback] promoted %s -> %s", tmp_path, final_path)
