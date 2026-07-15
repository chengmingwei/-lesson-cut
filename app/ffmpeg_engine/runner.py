# -*- coding: utf-8 -*-
"""runner：使用 subprocess 调度 ffmpeg，低优先级 + 进度解析 + 临时文件晋升。

PRD 7.1 要求 ffmpeg 子进程必须以 "Below Normal" 优先级执行，避免抢占 OBS 编解码。
Windows 下通过 ``BELOW_NORMAL_PRIORITY_CLASS`` + ``CREATE_NO_WINDOW`` 实现；
其它平台使用 ``os.nice(10)``。
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from ..utils.exceptions import FFmpegExecutionError, PipelineError
from ..utils.logger import get_logger
from .command_assembler import AssembledCommand
from .rollback import cleanup_tmp, promote_tmp
from .task import RenderTask, TaskStatus

_LOG = get_logger("ffmpeg.runner")

_RE_OUT_TIME = re.compile(r"^out_time_ms=(\d+)")
_RE_PROGRESS = re.compile(r"^progress=(\w+)")

if sys.platform.startswith("win"):
    _CREATE_FLAGS = 0x00004000 | 0x08000000  # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
else:
    _CREATE_FLAGS = 0


ProgressCallback = Callable[[RenderTask], None]


class RunnerCancelled(PipelineError):
    """任务在运行中被显式取消。"""

    def __init__(self, task_id: str) -> None:
        super().__init__("任务已取消", detail={"task_id": task_id})


def _popen(ffmpeg_path: Path, cmd_args: list[str]) -> subprocess.Popen[str]:
    """启动 ffmpeg 子进程。"""
    args = [str(ffmpeg_path)] + cmd_args
    try:
        return subprocess.Popen(
            args,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
            creationflags=_CREATE_FLAGS if sys.platform.startswith("win") else 0,
            preexec_fn=_nice if not sys.platform.startswith("win") else None,
            bufsize=1,
        )
    except OSError as exc:
        raise FFmpegExecutionError(
            "ffmpeg 无法启动", detail={"error": str(exc), "args": args[:6]},
        ) from exc


def _nice() -> None:
    """将当前进程 nice 值下调 10（POSIX only）。"""
    try:
        import os
        os.nice(10)
    except Exception:  # pragma: no cover
        pass


def _stderr_pump(proc: subprocess.Popen[str], sink: list[str]) -> None:
    """把 stderr 内容异步收集，用于失败时展示。"""
    if proc.stderr is None:
        return
    try:
        for line in proc.stderr:
            sink.append(line.rstrip("\n"))
            if len(sink) > 4000:
                del sink[:2000]  # 环形限流，避免超长视频吃内存
    except Exception:  # pragma: no cover
        pass


def _parse_progress_line(line: str, task: RenderTask) -> Optional[str]:
    """解析 -progress pipe:1 输出的一行；返回 progress= 字段（若匹配）。"""
    m = _RE_OUT_TIME.match(line)
    if m:
        task.out_time_ms = int(m.group(1)) // 1000  # microseconds -> ms
        if task.total_ms > 0:
            task.progress = min(1.0, task.out_time_ms / task.total_ms)
        return None
    m = _RE_PROGRESS.match(line)
    if m:
        return m.group(1)
    return None


def _estimate_total_ms(task: RenderTask) -> int:
    """依据 net duration 估算总毫秒数（用于进度显示）。"""
    from .command_assembler import _main_net_duration  # 延迟导入避免循环
    net = _main_net_duration(task.spec)
    intro = task.spec.compose.intro_duration if task.spec.compose_active() else 0.0
    outro = task.spec.compose.outro_duration if task.spec.compose_active() else 0.0
    transition = task.spec.compose.transition_seconds if task.spec.compose_active() else 0.0
    # 融合会缩短总时长 = intro+net+outro - 2*transition（简化估算）
    total = intro + net + outro - (2 * transition if task.spec.compose_active() else 0)
    return int(max(net, total) * 1000)


def run_task(
    ffmpeg_path: Path,
    task: RenderTask,
    assembled: AssembledCommand,
    on_progress: Optional[ProgressCallback] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """同步执行一次渲染任务；出错时清理 tmp 并抛异常。

    :param ffmpeg_path:  ffmpeg 可执行文件路径。
    :param task:         RenderTask 会被就地更新状态与进度。
    :param assembled:    :func:`assemble` 的产物。
    :param on_progress:  每次进度变化时回调（用于推 JS 事件）。
    :param cancel_event: 若被 set 则请求终止子进程。
    :raises FFmpegExecutionError: 子进程非 0 退出。
    :raises RunnerCancelled:      被显式取消。
    """
    task.status = TaskStatus.RUNNING
    task.started_at = time.time()
    task.total_ms = _estimate_total_ms(task)
    if on_progress:
        on_progress(task)
    proc = _popen(ffmpeg_path, assembled.args)
    stderr_lines: list[str] = []
    err_thread = threading.Thread(
        target=_stderr_pump, args=(proc, stderr_lines), daemon=True,
    )
    err_thread.start()
    try:
        _pump_stdout(proc, task, on_progress, cancel_event)
        rc = proc.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover
        proc.kill()
        rc = -1
    err_thread.join(timeout=2)
    if cancel_event is not None and cancel_event.is_set():
        _finalize_cancel(task, assembled)
        raise RunnerCancelled(task.task_id)
    if rc != 0:
        _finalize_failure(task, assembled, rc, stderr_lines)
        raise FFmpegExecutionError(
            "ffmpeg 渲染失败",
            detail={"returncode": rc, "stderr_tail": "\n".join(stderr_lines[-20:])},
        )
    _finalize_success(task, assembled, on_progress)


def _pump_stdout(
    proc: subprocess.Popen[str], task: RenderTask,
    on_progress: Optional[ProgressCallback],
    cancel_event: Optional[threading.Event],
) -> None:
    """读取 ffmpeg -progress 输出，同步更新 task 进度。"""
    if proc.stdout is None:
        return
    last_push = 0.0
    for line in proc.stdout:
        if cancel_event is not None and cancel_event.is_set():
            _terminate(proc)
            return
        stripped = line.strip()
        if not stripped:
            continue
        flag = _parse_progress_line(stripped, task)
        now = time.time()
        if on_progress and (now - last_push > 0.3 or flag == "end"):
            on_progress(task)
            last_push = now


def _terminate(proc: subprocess.Popen[str]) -> None:
    """安全地终止 ffmpeg 子进程。"""
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception as exc:  # pragma: no cover
        _LOG.warning("[runner] terminate failed, error=%s", exc)


def _finalize_success(
    task: RenderTask, assembled: AssembledCommand,
    on_progress: Optional[ProgressCallback],
) -> None:
    """成功路径：晋升 tmp 到最终文件。"""
    try:
        promote_tmp(assembled.tmp_output, task.spec.output_path)
    except OSError as exc:
        cleanup_tmp(assembled.tmp_output)
        task.status = TaskStatus.FAILED
        task.error = f"tmp promote 失败: {exc}"
        task.finished_at = time.time()
        if on_progress:
            on_progress(task)
        raise FFmpegExecutionError(
            "输出文件替换失败", detail={"error": str(exc)},
        ) from exc
    task.status = TaskStatus.SUCCESS
    task.progress = 1.0
    task.output_path = task.spec.output_path
    task.finished_at = time.time()
    if on_progress:
        on_progress(task)
    _LOG.info(
        "[runner] task=%s success, cost=%.2fs, out=%s",
        task.task_id, task.finished_at - task.started_at, task.output_path,
    )


def _finalize_failure(
    task: RenderTask, assembled: AssembledCommand,
    rc: int, stderr_lines: list[str],
) -> None:
    """失败路径：清理 tmp。"""
    cleanup_tmp(assembled.tmp_output)
    task.status = TaskStatus.FAILED
    task.error = f"ffmpeg rc={rc}, tail={' | '.join(stderr_lines[-5:])}"
    task.finished_at = time.time()
    _LOG.error(
        "[runner] task=%s failed, rc=%s, tail=%s",
        task.task_id, rc, stderr_lines[-3:],
    )


def _finalize_cancel(task: RenderTask, assembled: AssembledCommand) -> None:
    """取消路径：清理 tmp。"""
    cleanup_tmp(assembled.tmp_output)
    task.status = TaskStatus.CANCELED
    task.error = "用户取消"
    task.finished_at = time.time()
    _LOG.warning("[runner] task=%s canceled", task.task_id)
