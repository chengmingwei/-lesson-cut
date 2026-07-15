# -*- coding: utf-8 -*-
"""OBS 录制控制封装。

对上层暴露的动作：
- :meth:`get_status`   查询录制状态；
- :meth:`start`        开始录制（若已在录制则幂等直接返回状态）；
- :meth:`stop`         停止录制；
- :meth:`pause` / :meth:`resume` 暂停 / 恢复；
- :meth:`get_record_directory` 查询 OBS 当前录像输出目录。

同时订阅 ``obs.event.RecordStateChanged`` 事件, 转发到内部事件总线的
``recorder.state_changed`` 通道, 供 timer_manager 与 bridge 消费。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..utils.exceptions import ObsRequestError
from ..utils.logger import get_logger
from .event_bus import EventBus
from .ws_client import ObsWebSocketClient

_LOG = get_logger("obs.recorder")


@dataclass(frozen=True)
class RecordStatus:
    """OBS 录制状态快照。

    :ivar active:    是否正在录制。
    :ivar paused:    是否处于暂停。
    :ivar timecode:  当前录制时间戳（如 ``00:12:34.500``）。
    :ivar duration_ms: 录制毫秒数。
    :ivar bytes:     字节数（可为 0）。
    :ivar output_path: 输出目录（如 OBS 支持返回）。
    """

    active: bool
    paused: bool
    timecode: str
    duration_ms: int
    bytes: int
    output_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转换为前端字典。"""
        return {
            "active": self.active,
            "paused": self.paused,
            "timecode": self.timecode,
            "duration_ms": self.duration_ms,
            "bytes": self.bytes,
            "output_path": self.output_path,
        }


# obs-websocket v5 状态枚举 -> 我们的双开关表达
_ACTIVE_STATES: set[str] = {
    "OBS_WEBSOCKET_OUTPUT_STARTED",
    "OBS_WEBSOCKET_OUTPUT_RESUMED",
    "OBS_WEBSOCKET_OUTPUT_STARTING",
}
_PAUSED_STATES: set[str] = {"OBS_WEBSOCKET_OUTPUT_PAUSED"}
_STOPPED_STATES: set[str] = {
    "OBS_WEBSOCKET_OUTPUT_STOPPED",
    "OBS_WEBSOCKET_OUTPUT_STOPPING",
}


class ObsRecorder:
    """OBS 录制控制的高层门面。"""

    def __init__(self, client: ObsWebSocketClient, bus: EventBus) -> None:
        """构造函数。

        :param client: 已启动的 obs-websocket 客户端。
        :param bus:    事件总线。
        """
        self._client = client
        self._bus = bus
        # 订阅 OBS 录制事件, 转发到统一 topic
        self._bus.subscribe("obs.event.RecordStateChanged", self._on_state_event)

    # ------------------------------------------------------------------
    # 事件桥接
    # ------------------------------------------------------------------
    def _on_state_event(self, _event: str, payload: Any) -> None:
        """收到 OBS RecordStateChanged 时的处理。

        转成 ``recorder.state_changed`` 事件供 timer_manager 使用。
        """
        state = (payload or {}).get("outputState", "")
        active = state in _ACTIVE_STATES
        paused = state in _PAUSED_STATES
        stopped = state in _STOPPED_STATES
        _LOG.info(
            "[recorder] state event, raw=%s, active=%s, paused=%s, stopped=%s",
            state, active, paused, stopped,
        )
        self._bus.publish("recorder.state_changed", {
            "raw_state": state,
            "active": active,
            "paused": paused,
            "stopped": stopped,
            "output_path": (payload or {}).get("outputPath", ""),
        })

    # ------------------------------------------------------------------
    # 命令封装
    # ------------------------------------------------------------------
    def get_status(self) -> RecordStatus:
        """查询当前录制状态（不改变状态）。

        :raises ObsConnectionError: 未连接。
        :raises ObsRequestError:    请求失败。
        """
        data = self._client.call("GetRecordStatus")
        return RecordStatus(
            active=bool(data.get("outputActive", False)),
            paused=bool(data.get("outputPaused", False)),
            timecode=str(data.get("outputTimecode", "00:00:00.000")),
            duration_ms=int(data.get("outputDuration", 0) or 0),
            bytes=int(data.get("outputBytes", 0) or 0),
        )

    def start(self) -> RecordStatus:
        """开始录制；若已在录制则原样返回当前状态（幂等）。"""
        current = self.get_status()
        if current.active:
            _LOG.info("[recorder] 已在录制中, 忽略 start 调用")
            return current
        _LOG.info("[recorder] 开始录制")
        self._client.call("StartRecord")
        return self.get_status()

    def stop(self) -> RecordStatus:
        """停止录制；若未在录制返回当前状态（幂等）。"""
        current = self.get_status()
        if not current.active:
            _LOG.info("[recorder] 未在录制, 忽略 stop 调用")
            return current
        _LOG.info("[recorder] 停止录制")
        try:
            self._client.call("StopRecord")
        except ObsRequestError as exc:
            # 部分 OBS 版本 StopRecord 会返回额外字段, 若失败仍尝试再取一次状态
            _LOG.warning("[recorder] StopRecord 抛错, err=%s", exc)
        return self.get_status()

    def pause(self) -> RecordStatus:
        """暂停录制；未录制 / 已暂停时幂等返回。"""
        current = self.get_status()
        if not current.active or current.paused:
            _LOG.info("[recorder] 无需暂停, active=%s, paused=%s", current.active, current.paused)
            return current
        _LOG.info("[recorder] 暂停录制")
        self._client.call("PauseRecord")
        return self.get_status()

    def resume(self) -> RecordStatus:
        """恢复录制；未暂停时幂等返回。"""
        current = self.get_status()
        if not current.paused:
            _LOG.info("[recorder] 无需恢复, active=%s, paused=%s", current.active, current.paused)
            return current
        _LOG.info("[recorder] 恢复录制")
        self._client.call("ResumeRecord")
        return self.get_status()

    def get_record_directory(self) -> str:
        """查询 OBS 当前录像输出目录。

        :returns: 目录绝对路径；失败时返回空串（不抛出）。
        """
        try:
            data = self._client.call("GetRecordDirectory")
            return str(data.get("recordDirectory", ""))
        except ObsRequestError as exc:
            _LOG.warning("[recorder] GetRecordDirectory 失败, err=%s", exc)
            return ""
