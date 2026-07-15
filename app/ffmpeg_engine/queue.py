# -*- coding: utf-8 -*-
"""queue：串行渲染任务队列（PRD 4.2.1 并发控制）。

- 单线程消费者，串行执行 assemble + runner，保证 GPU/编码器资源不冲突；
- 支持 submit / cancel / list / snapshot / shutdown；
- 每次状态变化通过 EventBus 广播 ``render.task_update``、``render.task_done``。

设计上不做多并发，避免与 OBS 抢占硬件资源。若需未来扩展并发，可基于本类
外挂一个 ``ThreadPoolExecutor``。
"""

from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
from typing import Callable, Optional

from ..obs.event_bus import EventBus
from ..utils.exceptions import LessonCutError, PipelineError
from ..utils.logger import get_logger
from .command_assembler import assemble
from .rollback import cleanup_tmp
from .runner import RunnerCancelled, run_task
from .silence_builder import detect_silence
from .spec import RenderSpec
from .task import RenderTask, TaskStatus

_LOG = get_logger("ffmpeg.queue")


class RenderQueue:
    """渲染任务队列（PRD 4.2.1 · 支持最大并发数配置）。

    - ``max_concurrency=1`` 时行为等同于串行，避免与 OBS 抢占硬件编码器；
    - ``max_concurrency>1`` 时按用户配置真正并发多 worker 消费。

    :param bus:              事件总线（用于向前端推 task_update）。
    :param ffmpeg_path:      ffmpeg 可执行路径。
    :param ffprobe_path:     ffprobe 可执行路径（silencedetect 也用 ffmpeg，此参数保留扩展位）。
    :param max_concurrency:  同时执行的最大任务数（1~4），默认 1。
    """

    def __init__(
        self,
        bus: EventBus,
        ffmpeg_path: Path,
        ffprobe_path: Optional[Path] = None,
        max_concurrency: int = 1,
    ) -> None:
        self._bus = bus
        self._ffmpeg = Path(ffmpeg_path)
        self._ffprobe = Path(ffprobe_path) if ffprobe_path else self._ffmpeg
        self._pending: deque[RenderTask] = deque()
        self._all_tasks: dict[str, RenderTask] = {}
        # PRD 4.2.1 并发：running 任务 -> 该任务专属 cancel Event，供 cancel/shutdown 查表
        self._running: dict[str, threading.Event] = {}
        # 兼容旧代码：_current/_current_cancel 指向"最近一次开始"的任务（不保证一定是运行中）
        self._current: Optional[RenderTask] = None
        self._current_cancel: Optional[threading.Event] = None
        self._max_concurrency = self._clamp_concurrency(max_concurrency)
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._alive = False
        self._workers: list[threading.Thread] = []

    @staticmethod
    def _clamp_concurrency(value: int) -> int:
        """把并发数限制到 [1,4]，非法值一律回退为 1。"""
        try:
            n = int(value)
        except (TypeError, ValueError):
            return 1
        if n < 1:
            return 1
        if n > 4:
            return 4
        return n

    @property
    def max_concurrency(self) -> int:
        """当前配置的最大并发数（只读）。"""
        return self._max_concurrency

    # ----------- 生命周期 -----------

    def start(self) -> None:
        """启动 ``max_concurrency`` 个后台 worker 线程。"""
        with self._lock:
            if self._alive:
                return
            self._alive = True
            self._workers = []
            for idx in range(self._max_concurrency):
                t = threading.Thread(
                    target=self._loop,
                    name=f"render-queue-{idx}",
                    daemon=True,
                )
                t.start()
                self._workers.append(t)
        _LOG.info("[queue] started, workers=%d", self._max_concurrency)

    def shutdown(self, wait: bool = True) -> None:
        """请求关闭队列：广播 cancel 给所有运行中任务并等待所有 worker 退出。"""
        with self._lock:
            self._alive = False
            for evt in self._running.values():
                evt.set()
        self._wake.set()
        if wait:
            for t in self._workers:
                if t.is_alive():
                    t.join(timeout=8)
        _LOG.info("[queue] shutdown")

    # ----------- 对外 API -----------

    def submit(self, spec: RenderSpec, title: str = "") -> RenderTask:
        """入队一个 RenderTask，触发 worker 醒来消费。"""
        task = RenderTask(spec=spec, title=title or Path(spec.source_path).name)
        # PRD 4.2.5.3: 预先统计原文件字节数，失败不阻断提交
        try:
            src = Path(spec.source_path)
            if src.is_file():
                task.source_size = src.stat().st_size
        except OSError as exc:
            _LOG.warning("[queue] stat source failed: %s", exc)
        with self._lock:
            self._pending.append(task)
            self._all_tasks[task.task_id] = task
        self._emit_update(task)
        self._wake.set()
        _LOG.info(
            "[queue] submitted task=%s, source=%s, output=%s",
            task.task_id, spec.source_path, spec.output_path,
        )
        return task

    def cancel(self, task_id: str) -> bool:
        """取消任务：若未开始则直接置为 CANCELED；若正在执行则打断子进程。

        PENDING / PAUSED 两种非运行态都可直接取消；RUNNING 时在 ``_running``
        表中按 id 查找专属 cancel Event（并发安全）。
        """
        with self._lock:
            task = self._all_tasks.get(task_id)
            if task is None:
                return False
            if task.status in (TaskStatus.PENDING, TaskStatus.PAUSED):
                task.status = TaskStatus.CANCELED
                task.error = "用户取消"
                try:
                    self._pending.remove(task)
                except ValueError:
                    pass
                self._emit_update(task)
                return True
            if task.status == TaskStatus.RUNNING:
                evt = self._running.get(task_id)
                if evt is not None:
                    evt.set()
                    return True
        return False

    def pause(self, task_id: str) -> bool:
        """暂停任务：仅对 PENDING 态生效（从 pending 队列移除，状态置 PAUSED）。

        无法跨平台暂停正在运行的 ffmpeg 子进程（Windows 无 SIGSTOP），故运行中任务不提供真正的暂停；
        若需中断，请调用 :meth:`cancel` 。前端将根据状态隐藏/展示相应按钮。

        :param task_id: 任务 id。
        :returns:       True 表示暂停成功；False 表示任务不存在或状态不允许。
        """
        with self._lock:
            task = self._all_tasks.get(task_id)
            if task is None or task.status != TaskStatus.PENDING:
                return False
            task.status = TaskStatus.PAUSED
            try:
                self._pending.remove(task)
            except ValueError:
                pass
            self._emit_update(task)
            _LOG.info("[queue] paused task=%s", task_id)
            return True

    def resume(self, task_id: str) -> bool:
        """恢复已暂停任务至 PENDING 并重新入队。

        :param task_id: 任务 id。
        :returns:       True 表示恢复成功；False 表示任务不在 PAUSED 态。
        """
        with self._lock:
            task = self._all_tasks.get(task_id)
            if task is None or task.status != TaskStatus.PAUSED:
                return False
            task.status = TaskStatus.PENDING
            self._pending.append(task)
            self._emit_update(task)
        self._wake.set()
        _LOG.info("[queue] resumed task=%s", task_id)
        return True

    def remove(self, task_id: str) -> bool:
        """从历史列表中删除一个已终结的任务（非 RUNNING）。"""
        with self._lock:
            task = self._all_tasks.get(task_id)
            if task is None or task.status == TaskStatus.RUNNING:
                return False
            self._all_tasks.pop(task_id, None)
            return True

    def snapshot(self) -> list[dict]:
        """列出所有任务快照（按创建时间倒序）。"""
        with self._lock:
            items = list(self._all_tasks.values())
        items.sort(key=lambda t: t.created_at, reverse=True)
        return [t.to_dict() for t in items]

    def get(self, task_id: str) -> Optional[dict]:
        """按 id 取任务快照。"""
        with self._lock:
            task = self._all_tasks.get(task_id)
        return task.to_dict() if task else None

    # ----------- Worker 内部实现 -----------

    def _loop(self) -> None:
        """后台 worker 消费主循环。"""
        while True:
            self._wake.wait()
            self._wake.clear()
            with self._lock:
                if not self._alive:
                    return
                task = self._next_pending()
            if task is None:
                continue
            self._execute(task)

    def _next_pending(self) -> Optional[RenderTask]:
        """从 pending 队列中取下一个未取消的任务。"""
        while self._pending:
            candidate = self._pending.popleft()
            if candidate.status == TaskStatus.PENDING:
                return candidate
        return None

    def _execute(self, task: RenderTask) -> None:
        """执行单个任务的全流程（含 silence 探测 + assemble + runner）。"""
        cancel = threading.Event()
        with self._lock:
            self._running[task.task_id] = cancel
            self._current = task           # 兼容旧属性——并发时指向最后开始的那一个
            self._current_cancel = cancel
        try:
            self._maybe_detect_silence(task)
            assembled = assemble(task.spec)
            run_task(
                self._ffmpeg, task, assembled,
                on_progress=self._emit_update, cancel_event=cancel,
            )
            self._collect_output_size(task)
            self._bus.publish("render.task_done", task.to_dict())
        except RunnerCancelled:
            self._emit_update(task)
            self._bus.publish("render.task_done", task.to_dict())
        except LessonCutError as exc:
            self._mark_failed(task, exc)
        except Exception as exc:  # noqa: BLE001
            self._mark_failed(task, PipelineError(f"内部异常: {exc}"))
        finally:
            with self._lock:
                self._running.pop(task.task_id, None)
                if self._current is task:
                    self._current = None
                    self._current_cancel = None
            # 若还有 pending 立即再唤醒一次（启动其他空闲 worker）
            if self._pending:
                self._wake.set()

    def _collect_output_size(self, task: RenderTask) -> None:
        """任务成功后抓取成品字节数（PRD 4.2.5.3 压缩统计）。"""
        try:
            out = Path(task.output_path) if task.output_path else Path(task.spec.output_path)
            if out.is_file():
                task.output_size = out.stat().st_size
        except OSError as exc:
            _LOG.warning("[queue] stat output failed: %s", exc)

    def _maybe_detect_silence(self, task: RenderTask) -> None:
        """若 spec 启用了智能静音切除但没有 ranges，就先跑第一阶段探测。"""
        s = task.spec.silence
        if s is None or s.ranges:
            return
        ranges = detect_silence(
            self._ffmpeg, Path(task.spec.source_path),
            s.noise_db, s.duration_seconds,
        )
        s.ranges = ranges
        _LOG.info(
            "[queue] silence pre-detect done, task=%s, ranges=%d",
            task.task_id, len(ranges),
        )

    def _mark_failed(self, task: RenderTask, exc: LessonCutError) -> None:
        """标记任务失败并广播事件。"""
        task.status = TaskStatus.FAILED
        task.error = exc.message
        # 兜底清理 tmp
        try:
            tmp = Path(task.spec.output_path)
            cleanup_tmp(str(tmp.with_name(tmp.stem + ".tmp" + tmp.suffix)))
        except Exception:  # pragma: no cover
            pass
        self._emit_update(task)
        self._bus.publish("render.task_done", task.to_dict())
        _LOG.error("[queue] task=%s failed: %s", task.task_id, exc.message)

    def _emit_update(self, task: RenderTask) -> None:
        """广播 task_update 事件。"""
        try:
            self._bus.publish("render.task_update", task.to_dict())
        except Exception as exc:  # pragma: no cover
            _LOG.warning("[queue] emit_update failed: %s", exc)
