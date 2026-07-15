# -*- coding: utf-8 -*-
"""定时录制管控模块（PRD 4.1）。

暴露的对外类：
- :class:`TimerManager` —— 状态机主入口；
- :class:`TimerConfig`   —— 运行时参数集合；
- :class:`SegmentRecord` —— 单段录制记录；
- :class:`TimerState`    —— 状态枚举。
"""
from __future__ import annotations

from .state import TimerState  # noqa: F401
from .timer_manager import (  # noqa: F401
    SegmentRecord,
    TimerConfig,
    TimerManager,
    TimerSnapshot,
)
