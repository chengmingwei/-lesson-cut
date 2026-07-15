# -*- coding: utf-8 -*-
"""路径与文件通用工具。

提供：
- :func:`is_frozen`         判断当前是否运行于 PyInstaller onedir 冻结环境；
- :func:`get_app_root`      源码 / 冻结两种形态下的应用根目录；
- :func:`get_resource_path` 定位打包资源（``_MEIPASS`` 兼容）；
- :func:`atomic_write_text` 原子写文本文件；
- :func:`render_naming`     动态命名模板变量替换（``{date}`` 等）；
- :func:`ensure_dir`        目录不存在则创建。
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from .exceptions import ValidationError
from .logger import get_logger

_LOG = get_logger("utils.path")

# 允许出现在命名模板中的变量白名单
_ALLOWED_NAMING_VARS: frozenset[str] = frozenset({
    "date", "time", "datetime", "index", "duration", "title", "session",
})
_TEMPLATE_TOKEN_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def is_frozen() -> bool:
    """判断当前进程是否是 PyInstaller 冻结环境。

    :returns: True 表示运行在 onedir/onefile 打包产物中。
    """
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    """获取应用根目录（源码模式为仓库根，冻结模式为可执行文件目录）。

    :returns: ``pathlib.Path`` 对象。
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    # __file__ 位于 app/utils/path_utils.py，向上两级即仓库根
    return Path(__file__).resolve().parents[2]


def get_resource_path(*relative: str) -> Path:
    """定位打包资源路径，兼容 ``_MEIPASS`` 与源码模式。

    :param relative: 相对片段（相对于应用根或 _MEIPASS 根）。
    :returns:        绝对路径 ``pathlib.Path``。
    """
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        base = Path(getattr(sys, "_MEIPASS"))
    else:
        base = get_app_root()
    return base.joinpath(*relative)


def ensure_dir(path: Path) -> Path:
    """确保目录存在，若父目录缺失一起创建。

    :param path: 目录路径。
    :returns:    传入的 ``path``（便于链式使用）。
    :raises OSError: 目录创建失败时抛出。
    """
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    """原子写文本文件（先写到同目录临时文件，再 os.replace 覆盖）。

    :param target:   目标文件路径。
    :param content:  文本内容。
    :param encoding: 编码，默认 UTF-8。
    :returns:        无。
    :raises OSError: 写入或替换失败时抛出。
    """
    ensure_dir(target.parent)
    fd, tmp_path = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fp:
            fp.write(content)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_path, target)
        _LOG.debug("[atomic_write] ok, target=%s, bytes=%d", target, len(content))
    except Exception:
        # 失败时清理残留临时文件，避免磁盘泄漏
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            _LOG.warning("[atomic_write] 清理临时文件失败, tmp=%s", tmp_path)
        raise


def _resolve_naming_value(key: str, ctx: Mapping[str, Any]) -> str:
    """为命名模板变量解析对应文本，未知变量抛 ValidationError。

    :param key: 变量名。
    :param ctx: 上下文（可能包含 index/duration/title 等）。
    :returns:   替换后的字符串。
    :raises ValidationError: 变量不在白名单或缺失且无默认值时。
    """
    if key not in _ALLOWED_NAMING_VARS:
        raise ValidationError(
            f"命名模板包含未知变量: {key}",
            detail={"allowed": sorted(_ALLOWED_NAMING_VARS)},
        )
    now = datetime.now()
    defaults: dict[str, str] = {
        "date": now.strftime("%Y%m%d"),
        "time": now.strftime("%H%M%S"),
        "datetime": now.strftime("%Y%m%d_%H%M%S"),
        "index": "1",
        "duration": "0",
        "title": "lesson",
        "session": now.strftime("%Y%m%d_%H%M%S"),
    }
    if key in ctx and ctx[key] is not None:
        return str(ctx[key])
    return defaults[key]


def render_naming(template: str, ctx: Mapping[str, Any] | None = None) -> str:
    """将命名模板中的 ``{var}`` 占位符替换为实际值。

    :param template: 例如 ``{date}_{title}_{index}``。
    :param ctx:      上下文变量映射。可为 None。
    :returns:        替换后的字符串（未包含扩展名）。
    :raises ValidationError: 模板中出现未知变量。
    """
    context: Mapping[str, Any] = ctx or {}

    def _replace(match: re.Match[str]) -> str:
        return _resolve_naming_value(match.group(1), context)

    result = _TEMPLATE_TOKEN_RE.sub(_replace, template)
    # 剔除文件名中不合法的字符（Windows）
    illegal = '<>:"/\\|?*'
    cleaned = "".join(ch for ch in result if ch not in illegal)
    return cleaned.strip() or "lesson"
