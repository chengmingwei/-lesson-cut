# -*- coding: utf-8 -*-
"""配置持久化与校验子包。

- ``paths``    ``%APPDATA%/LessonCut`` 等运行时目录常量与工厂；
- ``schema``   全局设置字段的默认值与手写校验规则；
- ``settings`` JSON 持久化 + 原子写入 + 变更回调。
"""

from .paths import (
    AppPaths,
    get_app_paths,
)
from .schema import (
    DEFAULT_SETTINGS,
    SETTINGS_SCHEMA,
    validate_settings,
)
from .settings import SettingsStore

__all__ = [
    "AppPaths",
    "get_app_paths",
    "DEFAULT_SETTINGS",
    "SETTINGS_SCHEMA",
    "validate_settings",
    "SettingsStore",
]
