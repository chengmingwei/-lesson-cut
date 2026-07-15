# -*- coding: utf-8 -*-
"""OBS 集成子包（obs-websocket v5 客户端）。

- ``event_bus`` 进程内发布订阅，桥接 OBS 事件与前端
- ``ws_client`` 底层协议客户端（握手、鉴权、请求/响应/事件）
- ``recorder``  录制启停/暂停/状态查询封装
"""

from .event_bus import EventBus
from .recorder import ObsRecorder, RecordStatus
from .ws_client import ObsWebSocketClient

__all__ = [
    "EventBus",
    "ObsRecorder",
    "RecordStatus",
    "ObsWebSocketClient",
]
