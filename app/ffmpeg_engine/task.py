# -*- coding: utf-8 -*-
"""RenderTask 数据类与状态枚举。

用于队列与前端展示：每一次 assemble+runner 执行对应一个 RenderTask。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from .spec import RenderSpec


class TaskStatus(str, Enum):
    """任务状态枚举。"""

    PENDING = "pending"     # 已入队等待
    PAUSED = "paused"       # 用户暂停（仅 PENDING 阶段可暂停，运行中的 ffmpeg 子进程视为 cancel）
    RUNNING = "running"     # 正在执行 ffmpeg
    SUCCESS = "success"     # 成功完成
    FAILED = "failed"       # 执行失败
    CANCELED = "canceled"   # 用户取消


@dataclass
class RenderTask:
    """单次渲染任务的运行时实体。

    :ivar task_id:      唯一 id（uuid4 hex 前 12 位）。
    :ivar title:        面向用户展示的名称，默认取 source_path 文件名。
    :ivar spec:         渲染参数快照。
    :ivar status:       当前状态。
    :ivar progress:     0.0 ~ 1.0 的进度。
    :ivar out_time_ms:  ffmpeg -progress 的 out_time_ms（已处理毫秒数）。
    :ivar total_ms:     预估总毫秒数（依据 net duration）。
    :ivar error:        失败信息（成功时为空）。
    :ivar output_path:  最终产物路径（成功时为具体文件，其它状态为空）。
    :ivar created_at:   入队时间戳。
    :ivar started_at:   开始运行时间戳。
    :ivar finished_at:  结束时间戳。
    :ivar source_size:  原文件字节数（PRD 4.2.5.3 压缩统计）。
    :ivar output_size:  成品文件字节数。
    """

    spec: RenderSpec
    title: str = ""
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: TaskStatus = TaskStatus.PENDING
    progress: float = 0.0
    out_time_ms: int = 0
    total_ms: int = 0
    error: str = ""
    output_path: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    source_size: int = 0
    output_size: int = 0

    def to_dict(self) -> dict[str, Any]:
        """转前端友好字典。"""
        elapsed = 0.0
        if self.finished_at > 0 and self.started_at > 0:
            elapsed = round(self.finished_at - self.started_at, 3)
        ratio = 0.0
        if self.source_size > 0 and self.output_size > 0:
            ratio = round(self.output_size / self.source_size, 4)
        return {
            "task_id": self.task_id,
            "title": self.title or self.spec.source_path,
            "status": self.status.value,
            "progress": round(self.progress, 4),
            "out_time_ms": self.out_time_ms,
            "total_ms": self.total_ms,
            "error": self.error,
            "output_path": self.output_path,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "source_path": self.spec.source_path,
            "source_size": self.source_size,
            "output_size": self.output_size,
            "elapsed_seconds": elapsed,
            "size_ratio": ratio,
        }


def build_task(spec: RenderSpec, title: str = "") -> RenderTask:
    """便捷构造函数。"""
    return RenderTask(spec=spec, title=title or "")
