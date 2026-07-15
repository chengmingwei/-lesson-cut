# -*- coding: utf-8 -*-
"""RenderQueue 单测：pause / resume / cancel / remove / snapshot / source_size 统计。

用 monkeypatch 替换 :func:`app.ffmpeg_engine.queue.assemble` 与
:func:`run_task`，避免真的调起 ffmpeg。测试重心在于队列状态机 + PRD 4.2.1/4.2.5.3。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from app.ffmpeg_engine import queue as queue_mod
from app.ffmpeg_engine.queue import RenderQueue
from app.ffmpeg_engine.spec import RenderSpec
from app.ffmpeg_engine.task import TaskStatus
from app.obs.event_bus import EventBus


# ------------------------------------------------------------------
# 辅助工具
# ------------------------------------------------------------------

def _build_spec(source: Path, output: Path) -> RenderSpec:
    """构造一个最小可用的 RenderSpec（不启用任何子模块）。"""
    return RenderSpec(
        source_path=str(source), output_path=str(output),
        duration=5.0, width=1920, height=1080, fps=30.0, has_audio=True,
    )


def _write_dummy(path: Path, size: int = 1024) -> None:
    """写入固定字节的占位文件用于 stat().st_size。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


@pytest.fixture()
def stub_queue(monkeypatch, tmp_path):
    """构造一个不真正执行 ffmpeg 的 RenderQueue（worker 未启动）。"""
    # 阻断真正的 assemble / run_task
    monkeypatch.setattr(queue_mod, "assemble", lambda spec: ["ffmpeg", "-y"])
    monkeypatch.setattr(
        queue_mod, "run_task",
        lambda ff, task, cmd, on_progress, cancel_event: None,
    )
    bus = EventBus()
    q = RenderQueue(bus, ffmpeg_path=tmp_path / "ffmpeg.exe")
    yield q, bus, tmp_path
    q.shutdown(wait=False)


# ------------------------------------------------------------------
# 用例
# ------------------------------------------------------------------

def test_submit_records_source_size(stub_queue):
    """PRD 4.2.5.3: submit 时应预填 source_size 字段。"""
    q, _bus, tmp = stub_queue
    src = tmp / "clip.mp4"
    _write_dummy(src, size=2048)
    spec = _build_spec(src, tmp / "out.mp4")
    task = q.submit(spec, title="unit-1")
    assert task.status == TaskStatus.PENDING
    assert task.source_size == 2048
    snap = q.snapshot()
    assert snap[0]["source_size"] == 2048


def test_pause_and_resume_flow(stub_queue):
    """pause: PENDING -> PAUSED；resume: PAUSED -> PENDING 并重新入队。"""
    q, _bus, tmp = stub_queue
    src = tmp / "a.mp4"
    _write_dummy(src)
    task = q.submit(_build_spec(src, tmp / "a-out.mp4"))
    assert q.pause(task.task_id) is True
    assert q.get(task.task_id)["status"] == TaskStatus.PAUSED.value
    # 已经 PAUSED 再暂停应失败
    assert q.pause(task.task_id) is False
    # resume 应回到 PENDING
    assert q.resume(task.task_id) is True
    assert q.get(task.task_id)["status"] == TaskStatus.PENDING.value
    # 非 PAUSED 状态下 resume 应失败
    assert q.resume(task.task_id) is False


def test_cancel_from_paused(stub_queue):
    """PAUSED 状态下 cancel 应直接置为 CANCELED。"""
    q, _bus, tmp = stub_queue
    src = tmp / "b.mp4"
    _write_dummy(src)
    task = q.submit(_build_spec(src, tmp / "b-out.mp4"))
    assert q.pause(task.task_id) is True
    assert q.cancel(task.task_id) is True
    snap = q.get(task.task_id)
    assert snap["status"] == TaskStatus.CANCELED.value
    assert "取消" in snap["error"]


def test_cancel_pending_directly(stub_queue):
    """PENDING 状态下 cancel 直接置为 CANCELED（不启动 worker 也应生效）。"""
    q, _bus, tmp = stub_queue
    src = tmp / "c.mp4"
    _write_dummy(src)
    task = q.submit(_build_spec(src, tmp / "c-out.mp4"))
    assert q.cancel(task.task_id) is True
    assert q.get(task.task_id)["status"] == TaskStatus.CANCELED.value


def test_remove_forbidden_when_running(stub_queue, monkeypatch):
    """remove 不允许删除 RUNNING 中的任务。"""
    q, _bus, tmp = stub_queue
    src = tmp / "d.mp4"
    _write_dummy(src)
    task = q.submit(_build_spec(src, tmp / "d-out.mp4"))
    task.status = TaskStatus.RUNNING  # 手动模拟
    assert q.remove(task.task_id) is False
    task.status = TaskStatus.SUCCESS
    assert q.remove(task.task_id) is True
    assert q.get(task.task_id) is None


def test_snapshot_sorted_desc(stub_queue):
    """snapshot 按 created_at 倒序返回。"""
    q, _bus, tmp = stub_queue
    t1_src = tmp / "e1.mp4"; _write_dummy(t1_src)
    t1 = q.submit(_build_spec(t1_src, tmp / "e1-out.mp4"))
    time.sleep(0.01)
    t2_src = tmp / "e2.mp4"; _write_dummy(t2_src)
    t2 = q.submit(_build_spec(t2_src, tmp / "e2-out.mp4"))
    snap = q.snapshot()
    assert snap[0]["task_id"] == t2.task_id
    assert snap[1]["task_id"] == t1.task_id


def test_task_to_dict_computes_ratio_and_elapsed(tmp_path):
    """RenderTask.to_dict 在拥有 source/output/时间戳时计算比率与耗时。"""
    from app.ffmpeg_engine.task import RenderTask

    spec = _build_spec(tmp_path / "x.mp4", tmp_path / "y.mp4")
    task = RenderTask(spec=spec)
    task.source_size = 10_000
    task.output_size = 2_500
    task.started_at = 100.0
    task.finished_at = 102.5
    d = task.to_dict()
    assert d["size_ratio"] == 0.25
    assert d["elapsed_seconds"] == 2.5


def test_execute_end_to_end_success(monkeypatch, tmp_path):
    """启动 worker 走完一次成功任务，验证 output_size 被回填。"""
    monkeypatch.setattr(queue_mod, "assemble", lambda spec: ["ffmpeg", "-y"])

    def _fake_run(ff, task, cmd, on_progress, cancel_event):
        # 模拟渲染真的产出成品
        Path(task.spec.output_path).write_bytes(b"\x00" * 500)
        task.output_path = task.spec.output_path
        task.status = TaskStatus.SUCCESS
        task.finished_at = time.time()

    monkeypatch.setattr(queue_mod, "run_task", _fake_run)

    bus = EventBus()
    seen: list[dict] = []
    bus.subscribe("render.task_done", lambda _e, p: seen.append(p))
    q = RenderQueue(bus, ffmpeg_path=tmp_path / "ffmpeg.exe")
    q.start()
    try:
        src = tmp_path / "z.mp4"
        _write_dummy(src, size=2000)
        task = q.submit(_build_spec(src, tmp_path / "z-out.mp4"))
        # 等 done 事件回归（含 output_size 统计）
        deadline = time.time() + 3.0
        while time.time() < deadline and not seen:
            time.sleep(0.05)
        assert seen, "never received task_done"
        payload = seen[-1]
        assert payload["task_id"] == task.task_id
        assert payload["status"] == TaskStatus.SUCCESS.value
        assert payload["output_size"] == 500
        assert payload["source_size"] == 2000
        assert payload["size_ratio"] == pytest.approx(0.25, abs=1e-3)
    finally:
        q.shutdown(wait=True)


def test_pause_unknown_task(stub_queue):
    """未知 task_id 上 pause/resume/cancel/remove 都应返回 False。"""
    q, _bus, _tmp = stub_queue
    assert q.pause("no-such-id") is False
    assert q.resume("no-such-id") is False
    assert q.cancel("no-such-id") is False
    assert q.remove("no-such-id") is False


def test_max_concurrency_clamped():
    """PRD 4.2.1 并发数应限制在 [1,4]，非法值回退 1。"""
    bus = EventBus()
    q1 = RenderQueue(bus, ffmpeg_path=Path("x"), max_concurrency=0)
    assert q1.max_concurrency == 1
    q2 = RenderQueue(bus, ffmpeg_path=Path("x"), max_concurrency=10)
    assert q2.max_concurrency == 4
    q3 = RenderQueue(bus, ffmpeg_path=Path("x"), max_concurrency="bad")
    assert q3.max_concurrency == 1
    q4 = RenderQueue(bus, ffmpeg_path=Path("x"), max_concurrency=3)
    assert q4.max_concurrency == 3


def test_concurrent_workers_execute_in_parallel(monkeypatch, tmp_path):
    """PRD 4.2.1: max_concurrency>1 时多任务应并发执行，总耗时⚠接近单任务执行时长。"""
    monkeypatch.setattr(queue_mod, "assemble", lambda spec: ["ffmpeg", "-y"])

    barrier = threading.Barrier(2, timeout=3.0)

    def _fake_run(ff, task, cmd, on_progress, cancel_event):
        # 两个并发 worker 同时到达才能通过 barrier；若串行将 timeout 失败
        barrier.wait()
        Path(task.spec.output_path).write_bytes(b"\x00" * 10)
        task.output_path = task.spec.output_path
        task.status = TaskStatus.SUCCESS
        task.finished_at = time.time()

    monkeypatch.setattr(queue_mod, "run_task", _fake_run)

    bus = EventBus()
    done: list[dict] = []
    bus.subscribe("render.task_done", lambda _e, p: done.append(p))
    q = RenderQueue(bus, ffmpeg_path=tmp_path / "ffmpeg.exe", max_concurrency=2)
    q.start()
    try:
        for i in range(2):
            src = tmp_path / f"s{i}.mp4"
            _write_dummy(src)
            q.submit(_build_spec(src, tmp_path / f"o{i}.mp4"))
        deadline = time.time() + 5.0
        while time.time() < deadline and len(done) < 2:
            time.sleep(0.05)
        assert len(done) == 2, f"expected 2 done events, got {len(done)}"
    finally:
        q.shutdown(wait=True)
