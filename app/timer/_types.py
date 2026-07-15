# -*- coding: utf-8 -*-
"""定时录制状态机主入口（PRD 4.1）。

主要职责：
- 维护 :class:`TimerState` 状态机（IDLE/RECORDING/PAUSED/REST/FINISHED）；
- 驱动录制启停与暂停恢复, 与 :class:`ObsRecorder` 交互；
- 计算剩余时间 / 触发预告与到时提醒；
- 循环分段调度（PRD 4.1.5）；
- 订阅 OBS ``recorder.state_changed`` 事件, 保持前后端状态同步；
- 支持"结束本次课程并导出"（转 FINISHED, 上报 segments 供阶段 3 消费）。

线程模型：
- 一个 :mod:`threading` 后台守护线程做每秒 tick, 通过事件总线推送剩余时间；
- 所有状态变更在 :class:`threading.RLock` 下串行；
- 到时/预告/循环 REST 定时统一走同一个 tick 循环, 不再单独启用 Timer 线程,
  以简化暂停/恢复语义。
"""
from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from ..obs.event_bus import EventBus
from ..obs.recorder import ObsRecorder
from ..utils.exceptions import (
    IllegalStateError,
    LessonCutError,
    ObsConnectionError,
    ValidationError,
)
from ..utils.logger import get_logger
from .reminder import ReminderCenter
from .state import ALLOWED_TRANSITIONS, TimerState, is_transition_allowed

_LOG = get_logger("timer.manager")

_TICK_INTERVAL: float = 1.0
_VALID_PREWARN: set[int] = {0, 10, 30, 60, 120}
_VALID_ON_TIMEOUT: set[str] = {"remind_only", "auto_pause", "auto_stop"}


@dataclass
class TimerConfig:
    """定时器运行参数（PRD 4.1.1 / 4.1.5）。

    :ivar duration_minutes:   单段目标时长(分钟)。
    :ivar prewarn_seconds:    到时前多少秒发出预告(0 表示关闭)。
    :ivar on_timeout:         到时动作 remind_only/auto_pause/auto_stop。
    :ivar loop_enabled:       是否启用循环分段。
    :ivar loop_rest_seconds:  两段之间的休息秒数。
    :ivar loop_max_segments:  最多可录制的分段数。
    """

    duration_minutes: int = 15
    prewarn_seconds: int = 60
    on_timeout: str = "auto_pause"
    loop_enabled: bool = False
    loop_rest_seconds: int = 300
    loop_max_segments: int = 8

    def duration_seconds(self) -> int:
        """返回目标时长的秒数（供状态机内部使用）。"""
        return int(self.duration_minutes) * 60

    def validate(self) -> None:
        """字段合法性校验。

        :raises ValidationError: 任一字段不合法。
        """
        if not (1 <= int(self.duration_minutes) <= 180):
            raise ValidationError(
                "单段时长应在 1~180 分钟", detail={"value": self.duration_minutes})
        if int(self.prewarn_seconds) not in _VALID_PREWARN:
            raise ValidationError(
                f"预告秒数应取自 {sorted(_VALID_PREWARN)}",
                detail={"value": self.prewarn_seconds})
        if self.on_timeout not in _VALID_ON_TIMEOUT:
            raise ValidationError(
                f"到时动作应取自 {sorted(_VALID_ON_TIMEOUT)}",
                detail={"value": self.on_timeout})
        if not (10 <= int(self.loop_rest_seconds) <= 3600):
            raise ValidationError(
                "循环间隔应在 10~3600 秒", detail={"value": self.loop_rest_seconds})
        if not (1 <= int(self.loop_max_segments) <= 100):
            raise ValidationError(
                "最大分段数应在 1~100", detail={"value": self.loop_max_segments})


@dataclass
class SegmentRecord:
    """已完成的录制分段记录（供阶段 3 汇总合并使用）。

    :ivar index:        1-based 段号。
    :ivar started_at:   开始时刻(epoch 秒)。
    :ivar ended_at:     结束时刻(epoch 秒)。
    :ivar duration_ms:  OBS 返回的最终毫秒时长。
    :ivar output_path:  OBS 输出文件路径(可能为空)。
    """

    index: int
    started_at: float
    ended_at: float
    duration_ms: int
    output_path: str = ""


@dataclass
class TimerSnapshot:
    """定时器全量快照（前端每秒刷新使用）。"""

    state: str
    segment_index: int
    total_seconds: int
    elapsed_seconds: int
    remaining_seconds: int
    rest_remaining_seconds: int
    config: dict[str, Any] = field(default_factory=dict)
    segments: list[dict[str, Any]] = field(default_factory=list)
    last_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转字典供 JsApi 返回。"""
        return asdict(self)


# 提供给单测替换的可注入时钟；生产环境用 time.monotonic。
Clock = Callable[[], float]
