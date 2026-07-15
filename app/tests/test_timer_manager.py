# -*- coding: utf-8 -*-
"""TimerManager 状态机单元测试（PRD 4.1.1 ~ 4.1.5）。

用可注入时钟 + FakeRecorder + FakeReminder + 真实 EventBus 组合，
覆盖：
- 合法/非法状态转换；
- 手动 start/pause/resume/stop 与 tick 循环；
- 预告与到时事件；
- 三种到时动作 remind_only / auto_pause / auto_stop；
- 循环分段 REST → 下一段 → 达上限 FINISHED；
- OBS 主动 RecordStateChanged 回同步；
- end_session 汇总；
- 配置校验与录制中禁改核心节奏。
"""
from __future__ import annotations

import time
from typing import Any

import pytest

from app.obs.event_bus import EventBus
from app.timer import TimerConfig, TimerManager
from app.timer.reminder import ReminderCenter
from app.timer.state import TimerState
from app.utils.exceptions import IllegalStateError, ValidationError


class FakeClock:
    """可手动步进的时钟。"""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class FakeRecorder:
    """记录调用序列的假录制器（无 OBS）。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def start(self) -> Any:
        self.calls.append("start")
        return None

    def stop(self) -> Any:
        self.calls.append("stop")
        return None

    def pause(self) -> Any:
        self.calls.append("pause")
        return None

    def resume(self) -> Any:
        self.calls.append("resume")
        return None


class BusRecorder:
    """把总线发布的事件按顺序缓存, 便于断言。"""

    def __init__(self, bus: EventBus) -> None:
        self.events: list[tuple[str, Any]] = []
        bus.subscribe("*", self._on)

    def _on(self, event: str, payload: Any) -> None:
        self.events.append((event, payload))

    def only(self, name: str) -> list[Any]:
        return [p for e, p in self.events if e == name]


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture()
def bus() -> EventBus:
    return EventBus()


@pytest.fixture()
def recorder() -> FakeRecorder:
    return FakeRecorder()


@pytest.fixture()
def settings_snapshot():
    """默认所有提醒开启, 便于测试; 关闭 toast/sound 避免副作用。"""
    return {
        "reminder.light_enabled": True,
        "reminder.strong_enabled": True,
        "reminder.system_toast": False,
        "reminder.sound_enabled": False,
        "reminder.sound_file": "",
    }


@pytest.fixture()
def reminder(bus: EventBus, settings_snapshot):
    return ReminderCenter(bus=bus, settings_provider=lambda: settings_snapshot)


def make_manager(bus, recorder, reminder, clock, **cfg_overrides) -> TimerManager:
    cfg_kwargs = dict(
        duration_minutes=1,       # 60 秒方便快速跑
        prewarn_seconds=10,
        on_timeout="auto_pause",
        loop_enabled=False,
        loop_rest_seconds=10,
        loop_max_segments=3,
    )
    cfg_kwargs.update(cfg_overrides)
    cfg = TimerConfig(**cfg_kwargs)
    return TimerManager(bus=bus, recorder=recorder, reminder=reminder,
                        config=cfg, clock=clock)


# --------------------------------------------------------------------------
# 配置校验
# --------------------------------------------------------------------------
def test_config_validates_bounds():
    with pytest.raises(ValidationError):
        TimerConfig(duration_minutes=0).validate()
    with pytest.raises(ValidationError):
        TimerConfig(prewarn_seconds=17).validate()
    with pytest.raises(ValidationError):
        TimerConfig(on_timeout="explode").validate()
    with pytest.raises(ValidationError):
        TimerConfig(loop_rest_seconds=3).validate()
    with pytest.raises(ValidationError):
        TimerConfig(loop_max_segments=999).validate()


# --------------------------------------------------------------------------
# 基础生命周期
# --------------------------------------------------------------------------
def test_start_pause_resume_stop(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    snap = mgr.start()
    assert snap.state == "recording"
    assert recorder.calls == ["start"]

    clock.advance(20)
    mgr._tick_once()  # 触发一次 tick, 更新 elapsed
    assert mgr.snapshot().elapsed_seconds == 20

    snap = mgr.pause()
    assert snap.state == "paused"
    assert recorder.calls[-1] == "pause"

    clock.advance(999)  # 暂停期间时间流逝不计入
    assert mgr.snapshot().elapsed_seconds == 20

    snap = mgr.resume()
    assert snap.state == "recording"
    assert recorder.calls[-1] == "resume"

    clock.advance(5)
    assert 24 <= mgr.snapshot().elapsed_seconds <= 26

    snap = mgr.stop()
    assert snap.state == "idle"
    assert recorder.calls[-1] == "stop"


def test_illegal_transitions(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    with pytest.raises(IllegalStateError):
        mgr.pause()  # IDLE 时不能 pause
    with pytest.raises(IllegalStateError):
        mgr.resume()  # IDLE 时不能 resume
    mgr.start()
    with pytest.raises(IllegalStateError):
        mgr.resume()  # RECORDING 时不能 resume


# --------------------------------------------------------------------------
# 预告 / 到时事件
# --------------------------------------------------------------------------
def test_prewarn_emitted_once(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock,
                       duration_minutes=1, prewarn_seconds=10)
    rec = BusRecorder(bus)
    mgr.start()
    clock.advance(45)
    mgr._tick_once()
    assert rec.only("timer.prewarn") == []
    clock.advance(6)  # elapsed=51, remaining=9 <= 10
    mgr._tick_once()
    assert len(rec.only("timer.prewarn")) == 1
    clock.advance(2)
    mgr._tick_once()
    assert len(rec.only("timer.prewarn")) == 1  # 只触发一次


def test_timeout_auto_pause(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock,
                       duration_minutes=1, on_timeout="auto_pause")
    rec = BusRecorder(bus)
    mgr.start()
    clock.advance(60)
    mgr._tick_once()
    assert mgr.snapshot().state == "paused"
    assert "pause" in recorder.calls
    assert any(e == "timer.timeout" for e, _ in rec.events)


def test_timeout_auto_stop_no_loop(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock,
                       duration_minutes=1, on_timeout="auto_stop",
                       loop_enabled=False)
    mgr.start()
    clock.advance(61)
    mgr._tick_once()
    assert mgr.snapshot().state == "idle"
    assert recorder.calls.count("stop") == 1
    assert len(mgr.snapshot().segments) == 1


def test_timeout_auto_stop_loop_progresses(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock,
                       duration_minutes=1, on_timeout="auto_stop",
                       loop_enabled=True, loop_rest_seconds=10,
                       loop_max_segments=3)
    rec = BusRecorder(bus)
    mgr.start()  # segment 1
    clock.advance(61)
    mgr._tick_once()
    assert mgr.snapshot().state == "rest"
    # 快进 REST 结束
    clock.advance(11)
    mgr._tick_once()
    snap = mgr.snapshot()
    assert snap.state == "recording"
    assert snap.segment_index == 2
    # 触发第 2 段到时 -> REST -> 第 3 段
    clock.advance(61)
    mgr._tick_once()
    clock.advance(11)
    mgr._tick_once()
    snap = mgr.snapshot()
    assert snap.segment_index == 3
    # 第 3 段到时: 达 max -> FINISHED
    clock.advance(61)
    mgr._tick_once()
    snap = mgr.snapshot()
    assert snap.state == "finished"
    session_events = [p for e, p in rec.events if e == "timer.session_ended"]
    assert session_events, "应触发 timer.session_ended"
    assert session_events[-1].get("reason") == "max_segments"


def test_timeout_remind_only(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock,
                       duration_minutes=1, on_timeout="remind_only")
    mgr.start()
    clock.advance(61)
    mgr._tick_once()
    assert mgr.snapshot().state == "recording"  # 不改变状态
    # 再 tick 也不应重复无限触发 pause/stop
    mgr._tick_once()
    assert recorder.calls == ["start"]


# --------------------------------------------------------------------------
# end_session / reset
# --------------------------------------------------------------------------
def test_end_session_summarises_segments(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock, duration_minutes=1)
    rec = BusRecorder(bus)
    mgr.start()
    clock.advance(20)
    snap = mgr.end_session()
    assert snap.state == "finished"
    payloads = [p for e, p in rec.events if e == "timer.session_ended"]
    assert payloads and len(payloads[-1]["segments"]) == 1


def test_reset_from_finished(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock, duration_minutes=1)
    mgr.start()
    clock.advance(10)
    mgr.end_session()
    snap = mgr.reset()
    assert snap.state == "idle"
    assert snap.segment_index == 0
    assert snap.segments == []


def test_reset_blocked_during_recording(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start()
    with pytest.raises(IllegalStateError):
        mgr.reset()


# --------------------------------------------------------------------------
# OBS 事件回同步
# --------------------------------------------------------------------------
def test_obs_stopped_syncs_to_idle(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start()
    clock.advance(15)
    bus.publish("recorder.state_changed", {
        "raw_state": "OBS_WEBSOCKET_OUTPUT_STOPPED",
        "active": False, "paused": False, "stopped": True,
    })
    assert mgr.snapshot().state == "idle"


def test_obs_paused_syncs_to_paused(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start()
    clock.advance(5)
    bus.publish("recorder.state_changed", {
        "raw_state": "OBS_WEBSOCKET_OUTPUT_PAUSED",
        "active": True, "paused": True, "stopped": False,
    })
    assert mgr.snapshot().state == "paused"


# --------------------------------------------------------------------------
# 配置更新
# --------------------------------------------------------------------------
def test_configure_updates_in_idle(bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    merged = mgr.configure({"duration_minutes": 5, "prewarn_seconds": 30})
    assert merged.duration_minutes == 5
    assert merged.prewarn_seconds == 30


def test_configure_rejects_rhythm_change_while_recording(
        bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start()
    with pytest.raises(IllegalStateError):
        mgr.configure({"duration_minutes": 20})


def test_configure_allows_reminder_change_while_recording(
        bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start()
    merged = mgr.configure({"prewarn_seconds": 30, "on_timeout": "auto_stop"})
    assert merged.prewarn_seconds == 30
    assert merged.on_timeout == "auto_stop"


# --------------------------------------------------------------------------
# 后台 tick 线程
# --------------------------------------------------------------------------
def test_start_background_and_shutdown_idempotent(
        bus, recorder, reminder, clock):
    mgr = make_manager(bus, recorder, reminder, clock)
    mgr.start_background()
    mgr.start_background()  # 幂等
    time.sleep(0.05)
    mgr.shutdown()
    mgr.shutdown()  # 幂等
