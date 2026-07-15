# -*- coding: utf-8 -*-
"""Python 主动向前端推事件的辅助类。

pywebview 提供 :meth:`window.evaluate_js` 直接在 WebView 内执行 JS。
本模块将其封装为::

    emitter.emit("timer.tick", {...})

对应前端约定的调用：``window.__lc_bus__.emit("timer.tick", {...})``。

线程安全：多个后台线程可并发调用 :meth:`emit`；内部通过 pywebview
自身的调度保障；异常吞掉记日志，不会中断 UI。
"""

from __future__ import annotations

import json
import threading
from typing import Any, Optional

from ..utils.logger import get_logger

_LOG = get_logger("bridge.emit")


class FrontendEmitter:
    """事件推送门面。构造后调用 :meth:`attach_window` 绑定 pywebview 窗口。"""

    def __init__(self) -> None:
        """构造函数。"""
        self._window: Optional[Any] = None
        self._lock = threading.Lock()
        self._ready = threading.Event()

    def attach_window(self, window: Any) -> None:
        """绑定 pywebview Window 实例。

        :param window: :class:`webview.Window` 对象。
        """
        with self._lock:
            self._window = window
            self._ready.set()
        _LOG.info("[emit] window 已绑定")

    def detach(self) -> None:
        """解绑窗口（应用退出前调用）。"""
        with self._lock:
            self._window = None
            self._ready.clear()

    def emit(self, event: str, payload: Any = None) -> None:
        """向前端事件总线派发一次事件。

        :param event:   事件名（例如 ``timer.tick``）。
        :param payload: JSON 可序列化对象。
        :returns:       无。
        """
        if not self._ready.is_set():
            _LOG.debug("[emit] 尚未绑定窗口, 丢弃事件 %s", event)
            return
        try:
            serialized_event = json.dumps(event, ensure_ascii=False)
            serialized_payload = json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError) as exc:
            _LOG.warning("[emit] 序列化失败, event=%s, err=%s", event, exc)
            return
        script = self._build_script(serialized_event, serialized_payload)
        self._safe_evaluate(script, event)

    @staticmethod
    def _build_script(event_literal: str, payload_literal: str) -> str:
        """生成注入到 WebView 的 JS 表达式。"""
        return (
            "(function(){try{"
            "if(window.__lc_bus__ && typeof window.__lc_bus__.emit==='function'){"
            f"window.__lc_bus__.emit({event_literal},{payload_literal});"
            "}}catch(e){console.warn('lc_bus emit error', e);}})();"
        )

    def _safe_evaluate(self, script: str, event: str) -> None:
        """安全地调用 window.evaluate_js, 吞异常。"""
        window = self._window
        if window is None:
            return
        try:
            window.evaluate_js(script)
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("[emit] evaluate_js 抛错, event=%s, err=%s", event, exc)
