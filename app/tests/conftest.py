# -*- coding: utf-8 -*-
"""pytest 全局 fixture 与临时配置目录。

关键点：
- 强制把 :func:`get_app_paths` 指向临时目录，避免测试污染真实的 %APPDATA%；
- 复位 :mod:`logging`，防止各用例互相影响。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 让 `import app.xxx` 生效（当从仓库根目录运行 pytest 时）。
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def tmp_app_paths(tmp_path, monkeypatch):
    """构造一个临时 :class:`AppPaths` 并覆盖 :func:`get_app_paths` 返回值。"""
    from app.config import paths as paths_mod

    fake = paths_mod.AppPaths(
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        cache_dir=tmp_path / "cache",
        default_output_dir=tmp_path / "output",
        temp_dir=tmp_path / "tmp",
    )
    for directory in (fake.config_dir, fake.log_dir, fake.cache_dir,
                      fake.default_output_dir, fake.temp_dir):
        directory.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(paths_mod, "get_app_paths", lambda: fake)
    try:
        paths_mod.get_app_paths.cache_clear()  # type: ignore[attr-defined]
    except AttributeError:
        pass
    yield fake
