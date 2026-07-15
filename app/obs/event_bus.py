# -*- coding: utf-8 -*-
"""进程内发布订阅。

用于把 OBS 事件、定时器状态、任务队列进度等分发给前端 bridge。
线程安全：所有订阅/发布/移除操作在 :class:`threading.RLock` 下串行；
回调抛错不影响其他订阅者。
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from ..utils.logger import get_logger

_LOG = get_logger("obs.bus")

EventHandler = Callable[[str, Any], None]


class EventBus:
    """极简 pub/sub。事件名按 ``domain.action`` 命名约定。"""

    def __init__(self) -> None:
        """构造事件总线。"""
        self._lock = threading.RLock()
        self._subs: dict[str, list[EventHandler]] = {}
        self._wildcard: list[EventHandler] = []

    def subscribe(self, event: str, handler: EventHandler) -> None:
        """订阅事件；``event="*"`` 表示接收全部事件。

        :param event:   事件名（或 ``*``）。
        :param handler: ``(event_name, payload)`` 回调。
        """
        with self._lock:
            if event == "*":
                if handler not in self._wildcard:
                    self._wildcard.append(handler)
                return
            bucket = self._subs.setdefault(event, [])
            if handler not in bucket:
                bucket.append(handler)

    def unsubscribe(self, event: str, handler: EventHandler) -> None:
        """取消订阅；不存在则忽略。"""
        with self._lock:
            if event == "*":
                if handler in self._wildcard:
                    self._wildcard.remove(handler)
                return
            if event in self._subs and handler in self._subs[event]:
                self._subs[event].remove(handler)

    def publish(self, event: str, payload: Any) -> None:
        """发布事件, 同步调用全部订阅者。

        :param event:   事件名。
        :param payload: 事件负载（JSON 可序列化）。
        """
        with self._lock:
            targets: list[EventHandler] = list(self._subs.get(event, []))
            targets.extend(self._wildcard)
        for handler in targets:
            try:
                handler(event, payload)
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("[bus] handler 抛错, event=%s, handler=%s, err=%s", event, handler, exc)

    def clear(self) -> None:
        """清空所有订阅（关闭应用时调用）。"""
        with self._lock:
            self._subs.clear()
            self._wildcard.clear()
