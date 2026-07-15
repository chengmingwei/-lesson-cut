# -*- coding: utf-8 -*-
"""分级提醒调度（PRD 4.1.3）。

轻提醒：仅推事件到前端浮层（3s 自动消失）；
强提醒：同时触发前端模态窗、Windows Toast 与 winsound 提示音。

本模块不直接创建定时器 / 不修改状态，只作为 :class:`TimerManager`
调用的"输出通道"，保证副作用集中、便于单测替换。
"""
from __future__ import annotations

from typing import Any, Mapping

from ..obs.event_bus import EventBus
from ..utils.logger import get_logger
from ..utils.notify import play_sound, show_toast

_LOG = get_logger("timer.reminder")


class ReminderCenter:
    """提醒中心。所有对外的用户可见提醒都通过本类发出。"""

    def __init__(self, bus: EventBus, settings_provider) -> None:  # type: ignore[no-untyped-def]
        """构造函数。

        :param bus:               全局事件总线, 用于向前端推事件。
        :param settings_provider: 无参 callable, 返回当前设置字典的快照。
        """
        self._bus = bus
        self._get_settings = settings_provider

    # ------------------------------------------------------------------
    # 对外触发
    # ------------------------------------------------------------------
    def light(self, title: str, message: str, extra: Mapping[str, Any] | None = None) -> None:
        """发出一次轻提醒。

        :param title:   面向前端展示的标题。
        :param message: 详细描述。
        :param extra:   附加数据（例如 remaining_seconds）。
        """
        cfg = self._get_settings()
        if not bool(cfg.get("reminder.light_enabled", True)):
            _LOG.debug("[reminder] 轻提醒被关闭, 忽略 title=%s", title)
            return
        payload = self._payload("light", title, message, extra)
        self._bus.publish("reminder.show", payload)
        _LOG.info("[reminder] light, title=%s, message=%s", title, message)

    def strong(self, title: str, message: str, extra: Mapping[str, Any] | None = None) -> None:
        """发出一次强提醒（模态 + Toast + 声音）。"""
        cfg = self._get_settings()
        if not bool(cfg.get("reminder.strong_enabled", True)):
            _LOG.debug("[reminder] 强提醒被关闭, 降级为轻提醒 title=%s", title)
            self.light(title, message, extra)
            return
        payload = self._payload("strong", title, message, extra)
        self._bus.publish("reminder.show", payload)
        if bool(cfg.get("reminder.system_toast", True)):
            show_toast(title, message, duration=5)
        if bool(cfg.get("reminder.sound_enabled", True)):
            play_sound(cfg.get("reminder.sound_file") or None, blocking=False)
        _LOG.info("[reminder] strong, title=%s, message=%s", title, message)

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _payload(level: str, title: str, message: str,
                 extra: Mapping[str, Any] | None) -> dict[str, Any]:
        """组装事件负载。"""
        payload: dict[str, Any] = {
            "level": level,
            "title": title,
            "message": message,
        }
        if extra:
            payload.update(dict(extra))
        return payload
