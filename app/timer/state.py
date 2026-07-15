# -*- coding: utf-8 -*-
"""定时录制状态枚举与合法转换矩阵（PRD 4.1）。

状态说明：
- ``IDLE``      初始 / 停止后 / 尚未启动；
- ``RECORDING`` 正在录制（OBS 主动录制中）；
- ``PAUSED``    暂停中（OBS 已暂停但未停止）；
- ``REST``      循环分段间的休息期，等待自动开启下一段；
- ``FINISHED``  整节课已结束，等待流水线导出（阶段 3 消费）。

任何未在 :data:`ALLOWED_TRANSITIONS` 中定义的状态转换都视为非法，
:class:`app.utils.exceptions.IllegalStateError` 会被抛出。
"""
from __future__ import annotations

from enum import Enum


class TimerState(str, Enum):
    """录制状态枚举（继承 str 便于序列化到前端）。"""

    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"
    REST = "rest"
    FINISHED = "finished"


# 合法状态转换矩阵：source -> {target1, target2, ...}
ALLOWED_TRANSITIONS: dict[TimerState, set[TimerState]] = {
    TimerState.IDLE: {TimerState.RECORDING, TimerState.FINISHED},
    TimerState.RECORDING: {
        TimerState.PAUSED,
        TimerState.REST,
        TimerState.IDLE,
        TimerState.FINISHED,
    },
    TimerState.PAUSED: {
        TimerState.RECORDING,
        TimerState.IDLE,
        TimerState.FINISHED,
    },
    TimerState.REST: {
        TimerState.RECORDING,
        TimerState.IDLE,
        TimerState.FINISHED,
    },
    TimerState.FINISHED: set(),  # 终态
}


def is_transition_allowed(source: TimerState, target: TimerState) -> bool:
    """判断从 source 转到 target 是否合法。

    :param source: 源状态。
    :param target: 目标状态。
    :returns:      True 表示允许。
    """
    if source == target:
        return True  # 幂等
    return target in ALLOWED_TRANSITIONS.get(source, set())
