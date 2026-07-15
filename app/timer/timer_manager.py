# -*- coding: utf-8 -*-
"""定时录制状态机主类。

见 :mod:`app.timer._types` 了解 config / snapshot / segment 数据结构。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Mapping, Optional

from ..obs.event_bus import EventBus
from ..obs.recorder import ObsRecorder
from ..utils.exceptions import (
    IllegalStateError,
    LessonCutError,
    ObsConnectionError,
)
from ..utils.logger import get_logger
from ._types import (
    Clock,
    SegmentRecord,
    TimerConfig,
    TimerSnapshot,
)
from .reminder import ReminderCenter
from .state import TimerState, is_transition_allowed

_LOG = get_logger("timer.manager")
_TICK_INTERVAL: float = 1.0

# 重新导出以保持包外 API 稳定
__all__ = [
    "TimerConfig", "SegmentRecord", "TimerSnapshot", "TimerManager",
]


class TimerManager:
    """定时录制状态机主入口（PRD 4.1）。

    典型生命周期::

        mgr = TimerManager(bus, recorder, reminder, cfg)
        mgr.start_background()
        mgr.configure(patch)
        mgr.start()          # IDLE -> RECORDING
        mgr.pause()          # RECORDING -> PAUSED
        mgr.resume()         # PAUSED -> RECORDING
        mgr.stop()           # -> IDLE
        mgr.end_session()    # -> FINISHED, 汇总 segments
        mgr.shutdown()
    """

    def __init__(
        self,
        bus: EventBus,
        recorder: ObsRecorder,
        reminder: ReminderCenter,
        config: TimerConfig,
        clock: Optional[Clock] = None,
    ) -> None:
        """构造函数。

        :param bus:      事件总线（发布 timer.* / reminder.* 事件）。
        :param recorder: OBS 录制器。
        :param reminder: 提醒中心。
        :param config:   初始参数。
        :param clock:    可注入时钟(单测用), 默认使用 time.monotonic。
        """
        config.validate()
        self._bus = bus
        self._recorder = recorder
        self._reminder = reminder
        self._config: TimerConfig = config
        self._clock: Clock = clock or time.monotonic

        self._lock = threading.RLock()
        self._state: TimerState = TimerState.IDLE
        self._segment_index: int = 0
        self._segment_started_at: float = 0.0
        self._paused_elapsed: float = 0.0   # 暂停前累计的已录秒
        self._paused_at: float = 0.0
        self._rest_started_at: float = 0.0
        self._prewarn_fired: bool = False
        self._segments: list[SegmentRecord] = []
        self._last_error: str = ""

        self._stop_flag = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._bus.subscribe("recorder.state_changed", self._on_recorder_state)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start_background(self) -> None:
        """启动 tick 后台线程。幂等。"""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_flag.clear()
            self._thread = threading.Thread(
                target=self._tick_loop, name="timer-tick", daemon=True,
            )
            self._thread.start()
            _LOG.info("[timer] tick 线程已启动")

    def shutdown(self) -> None:
        """停止 tick 线程 (不改变状态)。应在应用退出前调用。"""
        self._stop_flag.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        _LOG.info("[timer] tick 线程已停止")

    # ------------------------------------------------------------------
    # 配置
    # ------------------------------------------------------------------
    def configure(self, patch: Mapping[str, Any]) -> TimerConfig:
        """更新参数（不重置状态）。仅在 IDLE/FINISHED 下允许全量修改。

        :param patch: 部分字段字典。
        :raises IllegalStateError: 在 RECORDING/PAUSED/REST 下修改敏感字段。
        :raises ValidationError:   参数不合法。
        """
        with self._lock:
            merged = _merge_config(self._config, patch)
            merged.validate()
            if self._state not in (TimerState.IDLE, TimerState.FINISHED):
                self._reject_sensitive_change(self._config, merged)
            self._config = merged
            _LOG.info("[timer] config 更新, %s", patch)
            self._emit_state()
            return merged

    @staticmethod
    def _reject_sensitive_change(old: TimerConfig, new: TimerConfig) -> None:
        """录制中禁止修改会改变节奏的字段, 只允许提醒相关字段热更新。"""
        rhythm_fields = (
            "duration_minutes", "loop_enabled",
            "loop_rest_seconds", "loop_max_segments",
        )
        for name in rhythm_fields:
            if getattr(old, name) != getattr(new, name):
                raise IllegalStateError(
                    "录制中禁止修改核心节奏参数, 请先停止后再修改",
                    detail={"field": name},
                )

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------
    def snapshot(self) -> TimerSnapshot:
        """返回当前完整快照。"""
        with self._lock:
            total = self._config.duration_seconds()
            elapsed = int(self._current_elapsed())
            remaining = max(0, total - elapsed)
            rest_remaining = self._current_rest_remaining()
            return TimerSnapshot(
                state=self._state.value,
                segment_index=self._segment_index,
                total_seconds=total,
                elapsed_seconds=elapsed,
                remaining_seconds=remaining,
                rest_remaining_seconds=rest_remaining,
                config=_config_to_dict(self._config),
                segments=[_seg_to_dict(s) for s in self._segments],
                last_error=self._last_error,
            )

    # ------------------------------------------------------------------
    # 用户操作
    # ------------------------------------------------------------------
    def start(self) -> TimerSnapshot:
        """启动录制并进入 RECORDING。"""
        with self._lock:
            self._require_transition(TimerState.RECORDING)
            self._segments.clear()
            self._segment_index = 1
            self._begin_recording_locked()
            return self.snapshot()

    def pause(self) -> TimerSnapshot:
        """暂停录制。"""
        with self._lock:
            if self._state != TimerState.RECORDING:
                raise IllegalStateError(
                    "只能在录制中暂停", detail={"state": self._state.value})
            elapsed = self._current_elapsed()
            self._paused_elapsed = elapsed
            self._paused_at = self._clock()
            self._safe_call_recorder("pause", self._recorder.pause)
            self._transition_locked(TimerState.PAUSED)
            return self.snapshot()

    def resume(self) -> TimerSnapshot:
        """恢复录制。"""
        with self._lock:
            if self._state != TimerState.PAUSED:
                raise IllegalStateError(
                    "只能在暂停中恢复", detail={"state": self._state.value})
            self._segment_started_at = self._clock() - self._paused_elapsed
            self._paused_elapsed = 0.0
            self._paused_at = 0.0
            self._safe_call_recorder("resume", self._recorder.resume)
            self._transition_locked(TimerState.RECORDING)
            return self.snapshot()

    def stop(self) -> TimerSnapshot:
        """停止当前段并回到 IDLE (不进入 REST, 不递增段号)。"""
        with self._lock:
            if self._state == TimerState.IDLE:
                return self.snapshot()
            self._close_segment_locked(reason="user_stop")
            self._safe_call_recorder("stop", self._recorder.stop)
            self._transition_locked(TimerState.IDLE)
            return self.snapshot()

    def end_session(self) -> TimerSnapshot:
        """结束本次课程 (转 FINISHED, 汇总 segments 供导出)。"""
        with self._lock:
            if self._state in (TimerState.RECORDING, TimerState.PAUSED):
                self._close_segment_locked(reason="end_session")
                self._safe_call_recorder("stop", self._recorder.stop)
            self._transition_locked(TimerState.FINISHED)
            payload = {
                "segments": [_seg_to_dict(s) for s in self._segments],
                "config": _config_to_dict(self._config),
            }
            self._bus.publish("timer.session_ended", payload)
            _LOG.info("[timer] session_ended, segments=%d", len(self._segments))
            return self.snapshot()

    def reset(self) -> TimerSnapshot:
        """从 FINISHED / IDLE 复位为可再次 start 的初始态。"""
        with self._lock:
            if self._state in (TimerState.RECORDING, TimerState.PAUSED, TimerState.REST):
                raise IllegalStateError(
                    "请先停止再复位", detail={"state": self._state.value})
            self._segments.clear()
            self._segment_index = 0
            self._last_error = ""
            self._state = TimerState.IDLE
            self._emit_state()
            return self.snapshot()

    # ------------------------------------------------------------------
    # 内部：状态转换
    # ------------------------------------------------------------------
    def _require_transition(self, target: TimerState) -> None:
        """确保当前 -> target 合法, 否则抛 IllegalStateError。"""
        if not is_transition_allowed(self._state, target):
            raise IllegalStateError(
                f"非法状态转换 {self._state.value} -> {target.value}",
                detail={"from": self._state.value, "to": target.value},
            )

    def _transition_locked(self, target: TimerState) -> None:
        """执行状态转换 (需在锁内调用)。"""
        self._require_transition(target)
        if self._state == target:
            return
        old = self._state
        self._state = target
        _LOG.info("[timer] transition %s -> %s (segment=%d)",
                  old.value, target.value, self._segment_index)
        self._emit_state()

    def _emit_state(self) -> None:
        """向 bus 广播 timer.state_changed 事件。"""
        snap = self._build_snapshot_unlocked()
        self._bus.publish("timer.state_changed", snap.to_dict())

    def _build_snapshot_unlocked(self) -> TimerSnapshot:
        """已在锁内的快照构造(避免嵌套锁)。"""
        total = self._config.duration_seconds()
        elapsed = int(self._current_elapsed())
        return TimerSnapshot(
            state=self._state.value,
            segment_index=self._segment_index,
            total_seconds=total,
            elapsed_seconds=elapsed,
            remaining_seconds=max(0, total - elapsed),
            rest_remaining_seconds=self._current_rest_remaining(),
            config=_config_to_dict(self._config),
            segments=[_seg_to_dict(s) for s in self._segments],
            last_error=self._last_error,
        )

    # ------------------------------------------------------------------
    # 内部：录制段
    # ------------------------------------------------------------------
    def _begin_recording_locked(self) -> None:
        """启动一段新的录制(需在锁内)。"""
        self._segment_started_at = self._clock()
        self._paused_elapsed = 0.0
        self._paused_at = 0.0
        self._prewarn_fired = False
        self._safe_call_recorder("start", self._recorder.start)
        self._transition_locked(TimerState.RECORDING)

    def _close_segment_locked(self, reason: str) -> None:
        """收尾当前段, 追加到 segments 列表(需在锁内)。"""
        elapsed_ms = int(self._current_elapsed() * 1000)
        if elapsed_ms <= 0:
            return
        record = SegmentRecord(
            index=self._segment_index,
            started_at=self._segment_started_at,
            ended_at=self._clock(),
            duration_ms=elapsed_ms,
        )
        self._segments.append(record)
        self._bus.publish("timer.segment_completed", {
            "index": record.index,
            "duration_ms": record.duration_ms,
            "reason": reason,
        })
        _LOG.info("[timer] segment closed, index=%d, ms=%d, reason=%s",
                  record.index, elapsed_ms, reason)

    def _current_elapsed(self) -> float:
        """计算当前段已录秒数(考虑暂停)。"""
        if self._state == TimerState.RECORDING:
            return self._clock() - self._segment_started_at
        if self._state == TimerState.PAUSED:
            return self._paused_elapsed
        return 0.0

    def _current_rest_remaining(self) -> int:
        """计算 REST 剩余秒数, 非 REST 时返回 0。"""
        if self._state != TimerState.REST:
            return 0
        elapsed = self._clock() - self._rest_started_at
        return max(0, int(self._config.loop_rest_seconds - elapsed))

    # ------------------------------------------------------------------
    # 内部：tick 循环
    # ------------------------------------------------------------------
    def _tick_loop(self) -> None:
        """后台线程主循环, 每秒推 tick 与处理到时/预告/REST。"""
        while not self._stop_flag.is_set():
            try:
                self._tick_once()
            except Exception as exc:  # noqa: BLE001
                _LOG.exception("[timer] tick 异常: %s", exc)
            self._stop_flag.wait(_TICK_INTERVAL)

    def _tick_once(self) -> None:
        """单次 tick 处理。"""
        with self._lock:
            snap = self._build_snapshot_unlocked()
            self._bus.publish("timer.tick", snap.to_dict())
            if self._state == TimerState.RECORDING:
                self._maybe_prewarn_locked(snap)
                if snap.remaining_seconds <= 0:
                    self._handle_timeout_locked()
            elif self._state == TimerState.REST and snap.rest_remaining_seconds <= 0:
                self._advance_next_segment_locked()

    def _maybe_prewarn_locked(self, snap: TimerSnapshot) -> None:
        """到达预告点时触发轻提醒(需在锁内)。"""
        pw = int(self._config.prewarn_seconds)
        if pw <= 0 or self._prewarn_fired:
            return
        if snap.remaining_seconds <= pw:
            self._prewarn_fired = True
            self._reminder.light(
                title="录制即将到时",
                message=f"距离本段结束还有 {snap.remaining_seconds} 秒",
                extra={"remaining_seconds": snap.remaining_seconds},
            )
            self._bus.publish("timer.prewarn", {
                "remaining_seconds": snap.remaining_seconds,
                "segment_index": snap.segment_index,
            })

    def _handle_timeout_locked(self) -> None:
        """到时动作分发(需在锁内)。"""
        action = self._config.on_timeout
        self._bus.publish("timer.timeout", {
            "segment_index": self._segment_index, "action": action,
        })
        self._reminder.strong(
            title="录制到时",
            message=f"第 {self._segment_index} 段已到设定时长",
            extra={"action": action, "segment_index": self._segment_index},
        )
        if action == "remind_only":
            return
        if action == "auto_pause":
            self._auto_pause_locked()
        elif action == "auto_stop":
            self._auto_stop_or_next_locked()

    def _auto_pause_locked(self) -> None:
        """到时自动暂停 (RECORDING -> PAUSED)。"""
        try:
            self._paused_elapsed = self._current_elapsed()
            self._paused_at = self._clock()
            self._safe_call_recorder("pause", self._recorder.pause)
            self._transition_locked(TimerState.PAUSED)
        except IllegalStateError:
            pass

    def _auto_stop_or_next_locked(self) -> None:
        """到时自动停止：单次模式回 IDLE；循环模式进入 REST 或结束会话。"""
        self._close_segment_locked(reason="auto_stop")
        self._safe_call_recorder("stop", self._recorder.stop)
        if not self._config.loop_enabled:
            self._transition_locked(TimerState.IDLE)
            return
        if self._segment_index >= int(self._config.loop_max_segments):
            _LOG.info("[timer] 达到最大分段数, 结束会话")
            self._transition_locked(TimerState.FINISHED)
            self._bus.publish("timer.session_ended", {
                "segments": [_seg_to_dict(s) for s in self._segments],
                "config": _config_to_dict(self._config),
                "reason": "max_segments",
            })
            return
        self._rest_started_at = self._clock()
        self._transition_locked(TimerState.REST)

    def _advance_next_segment_locked(self) -> None:
        """REST 结束后自动开启下一段。"""
        self._segment_index += 1
        _LOG.info("[timer] REST 结束, 启动下一段, index=%d", self._segment_index)
        self._begin_recording_locked()

    # ------------------------------------------------------------------
    # 内部：OBS 事件回同步
    # ------------------------------------------------------------------
    def _on_recorder_state(self, _event: str, payload: Any) -> None:
        """收到 OBS RecordStateChanged 时同步本地状态。

        - OBS 主动停止 -> 若我们仍在 RECORDING/PAUSED, 关闭当前段并回到 IDLE;
        - OBS 恢复/暂停 -> 校准 paused/recording 分支;
        - 出错状态 -> 记录 last_error 并回 IDLE。
        """
        info = payload or {}
        stopped = bool(info.get("stopped"))
        paused = bool(info.get("paused"))
        active = bool(info.get("active"))
        with self._lock:
            if stopped and self._state in (
                    TimerState.RECORDING, TimerState.PAUSED):
                _LOG.warning("[timer] OBS 主动停止, 同步为 IDLE")
                self._close_segment_locked(reason="obs_stopped")
                self._transition_locked(TimerState.IDLE)
                return
            if paused and self._state == TimerState.RECORDING:
                self._paused_elapsed = self._current_elapsed()
                self._paused_at = self._clock()
                self._transition_locked(TimerState.PAUSED)
                return
            if active and (not paused) and self._state == TimerState.PAUSED:
                self._segment_started_at = self._clock() - self._paused_elapsed
                self._paused_elapsed = 0.0
                self._transition_locked(TimerState.RECORDING)

    # ------------------------------------------------------------------
    # 内部：安全调用录制器
    # ------------------------------------------------------------------
    def _safe_call_recorder(self, action: str, func: Callable[[], Any]) -> None:
        """调用 OBS 动作, 捕获常见异常记入 last_error 而不中断状态机。

        对 ObsConnectionError: 记录 last_error 但仍推进状态,
        便于用户先离线设置好参数、再启动 OBS 时状态一致。
        """
        try:
            func()
            self._last_error = ""
        except ObsConnectionError as exc:
            self._last_error = f"OBS 未连接: {exc.message}"
            _LOG.warning("[timer] %s: OBS 未连接, 忽略", action)
        except LessonCutError as exc:
            self._last_error = f"OBS {action} 失败: {exc.message}"
            _LOG.warning("[timer] %s 失败: %s", action, exc.message)


# ----------------------------------------------------------------------
# 辅助工具
# ----------------------------------------------------------------------
def _merge_config(base: TimerConfig, patch: Mapping[str, Any]) -> TimerConfig:
    """把 patch 合并到 base, 返回新的 TimerConfig。"""
    data = _config_to_dict(base)
    for key, value in patch.items():
        if key in data and value is not None:
            data[key] = value
    return TimerConfig(**data)


def _config_to_dict(cfg: TimerConfig) -> dict[str, Any]:
    """把 TimerConfig 转普通 dict。"""
    return {
        "duration_minutes": cfg.duration_minutes,
        "prewarn_seconds": cfg.prewarn_seconds,
        "on_timeout": cfg.on_timeout,
        "loop_enabled": cfg.loop_enabled,
        "loop_rest_seconds": cfg.loop_rest_seconds,
        "loop_max_segments": cfg.loop_max_segments,
    }


def _seg_to_dict(record: SegmentRecord) -> dict[str, Any]:
    """把 SegmentRecord 转普通 dict。"""
    return {
        "index": record.index,
        "started_at": record.started_at,
        "ended_at": record.ended_at,
        "duration_ms": record.duration_ms,
        "output_path": record.output_path,
    }
