# -*- coding: utf-8 -*-
"""全局设置持久化。

设计要点：
- 存储路径固定为 :attr:`AppPaths.settings_file`；
- 读写在同一 :class:`threading.RLock` 下串行，避免并发损坏；
- 写入前先做 :func:`validate_settings`，写入通过 :func:`atomic_write_text` 保证原子性；
- 支持监听变更（``on_change`` 回调，用于运行时热更新硬件加速开关等）。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from ..utils.exceptions import ConfigError, ValidationError
from ..utils.logger import get_logger
from ..utils.path_utils import atomic_write_text
from .paths import AppPaths, get_app_paths
from .schema import DEFAULT_SETTINGS, validate_settings

_LOG = get_logger("config.settings")

ChangeListener = Callable[[Mapping[str, Any], Mapping[str, Any]], None]


class SettingsStore:
    """全局设置存储。

    典型用法::

        store = SettingsStore()
        store.load()
        value = store.get("timer.duration_minutes")
        store.update({"timer.duration_minutes": 20})
    """

    def __init__(self, paths: Optional[AppPaths] = None) -> None:
        """构造函数。

        :param paths: 目录集合，None 表示使用默认 :func:`get_app_paths`。
        """
        self._paths: AppPaths = paths or get_app_paths()
        self._lock = threading.RLock()
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._loaded: bool = False
        self._listeners: list[ChangeListener] = []

    # ------------------------------------------------------------------
    # 读取相关
    # ------------------------------------------------------------------
    @property
    def file_path(self) -> Path:
        """返回 settings.json 完整路径（只读属性）。"""
        return self._paths.settings_file

    def snapshot(self) -> dict[str, Any]:
        """获取全部配置的深拷贝。

        :returns: dict[str, Any] 完整配置。
        """
        with self._lock:
            return dict(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        """按 SCHEMA key 读取单个字段。

        :param key:     schema 中的字段名（例如 ``timer.duration_minutes``）。
        :param default: key 不存在时的兜底值（应仅在测试中使用）。
        :returns:       字段值。
        """
        with self._lock:
            return self._data.get(key, default)

    # ------------------------------------------------------------------
    # 加载与写入
    # ------------------------------------------------------------------
    def load(self) -> dict[str, Any]:
        """从磁盘加载配置，若文件缺失则用默认值初始化并落盘一次。

        :returns:   归一化后的完整配置字典。
        :raises ConfigError: 文件损坏且无法回退时抛出。
        """
        with self._lock:
            if not self.file_path.exists():
                _LOG.info("[settings] 配置文件不存在, 使用默认值并初始化, path=%s", self.file_path)
                self._data = dict(DEFAULT_SETTINGS)
                self._persist_locked()
                self._loaded = True
                return dict(self._data)
            try:
                raw = self.file_path.read_text(encoding="utf-8")
                payload = json.loads(raw) if raw.strip() else {}
            except (OSError, json.JSONDecodeError) as exc:
                _LOG.error("[settings] 加载失败, 使用默认值兜底, error=%s", exc)
                self._data = dict(DEFAULT_SETTINGS)
                self._loaded = True
                return dict(self._data)
            try:
                self._data = validate_settings(payload)
            except ValidationError as exc:
                _LOG.warning("[settings] 校验失败, 使用默认值, detail=%s", exc.detail)
                self._data = dict(DEFAULT_SETTINGS)
            self._loaded = True
            _LOG.info("[settings] 已加载 %d 个字段", len(self._data))
            return dict(self._data)

    def update(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        """合并式更新配置并原子落盘。

        :param patch: 部分字段的键值对，未提供的字段保持不变。
        :returns:     归一化后的完整配置字典。
        :raises ValidationError: 任一字段校验失败。
        :raises ConfigError:     磁盘写入失败。
        """
        with self._lock:
            before = dict(self._data)
            merged = dict(self._data)
            merged.update({k: v for k, v in patch.items() if v is not None})
            validated = validate_settings(merged)
            self._data = validated
            self._persist_locked()
            after = dict(self._data)
        self._notify(before, after)
        _LOG.info("[settings] 更新完成, changed_keys=%s", list(patch.keys()))
        return after

    def reset_to_default(self) -> dict[str, Any]:
        """重置为默认值并落盘。

        :returns: 默认配置字典。
        :raises ConfigError: 落盘失败。
        """
        return self.update(DEFAULT_SETTINGS)

    # ------------------------------------------------------------------
    # 变更监听
    # ------------------------------------------------------------------
    def add_listener(self, listener: ChangeListener) -> None:
        """注册变更监听器（幂等，重复添加只保留一次）。

        :param listener: ``(before, after)`` 双参回调。
        """
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: ChangeListener) -> None:
        """移除变更监听器（不存在则忽略）。"""
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------
    def _persist_locked(self) -> None:
        """在持有锁的情况下将当前状态原子写入磁盘。

        :raises ConfigError: 写入失败。
        """
        try:
            text = json.dumps(self._data, ensure_ascii=False, indent=2, sort_keys=True)
            atomic_write_text(self.file_path, text)
        except OSError as exc:
            raise ConfigError(
                "配置写入失败, 请检查磁盘权限",
                detail={"path": str(self.file_path), "error": str(exc)},
            ) from exc

    def _notify(self, before: Mapping[str, Any], after: Mapping[str, Any]) -> None:
        """对外触发变更回调, 单个回调抛错不阻塞其他回调。"""
        for listener in list(self._listeners):
            try:
                listener(before, after)
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("[settings] listener 抛错, listener=%s, err=%s", listener, exc)
