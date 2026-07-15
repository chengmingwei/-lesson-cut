# -*- coding: utf-8 -*-
"""端到端场景验证脚本（直接调用业务层, 与前端 JS API 走同一后端路径）。

覆盖：视频探测、纯压缩(NVENC/libx264)、首尾裁剪、文字水印、合成、设置读写。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config.settings import SettingsStore  # noqa: E402
from app.ffmpeg_engine.hw_detector import detect_hardware  # noqa: E402
from app.ffmpeg_engine.locator import locate_ffmpeg  # noqa: E402
from app.ffmpeg_engine.probe import probe_media  # noqa: E402
from app.ffmpeg_engine.queue import RenderQueue  # noqa: E402
from app.ffmpeg_engine.spec import (  # noqa: E402
    ComposeSpec, CompressSpec, CropSpec, RenderSpec,
    TextWatermark, WatermarkSpec,
)
from app.ffmpeg_engine.task import TaskStatus  # noqa: E402
from app.obs.event_bus import EventBus  # noqa: E402

TEST_DIR = Path(r"D:\cmw\work_space\training_dev\lang-chain-graph-hands\test_vedios")
SRC_MAIN = TEST_DIR / "2026-07-15 00-12-42.mp4"
SRC_INTRO = TEST_DIR / "2026-07-15 00-11-04.mp4"
OUT_DIR = ROOT / "build" / "e2e_out"


def _wait_for_task(queue: RenderQueue, task_id: str, timeout: float = 300.0) -> dict:
    """轮询任务直到结束, 返回最终快照。"""
    start = time.time()
    last_progress = -1.0
    while time.time() - start < timeout:
        snap = queue.get(task_id)
        if snap:
            if snap["progress"] > last_progress + 0.1:
                last_progress = snap["progress"]
                print(f"       progress={snap['progress']:.2f}, status={snap['status']}")
            if snap["status"] in (
                TaskStatus.SUCCESS.value, TaskStatus.FAILED.value, TaskStatus.CANCELED.value,
            ):
                return snap
        time.sleep(0.5)
    raise TimeoutError(f"task {task_id} timeout after {timeout}s")


def _run_case(queue: RenderQueue, name: str, spec: RenderSpec) -> tuple[bool, dict]:
    task = queue.submit(spec, title=name)
    print(f"\n[case] submit {name}, task_id={task.task_id}")
    result = _wait_for_task(queue, task.task_id)
    ok = result["status"] == TaskStatus.SUCCESS.value
    tag = "PASS" if ok else "FAIL"
    print(f"[case] {tag} {name} => {result['status']}, error={result.get('error') or ''}")
    if ok and result.get("output_path"):
        p = Path(result["output_path"])
        if p.is_file():
            print(f"       output={p}, size={p.stat().st_size / 1024 / 1024:.1f}MB")
    return ok, result


def main() -> int:
    if not SRC_MAIN.is_file():
        print(f"ERROR: 测试视频不存在: {SRC_MAIN}")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for f in OUT_DIR.glob("*.mp4"):
        try:
            f.unlink()
        except OSError:
            pass

    print("=" * 60)
    print("Phase A: 设置系统读取")
    print("=" * 60)
    settings = SettingsStore()
    settings.load()
    print(f"  obs.host={settings.get('obs.host')}, obs.port={settings.get('obs.port')}")
    print(f"  hw.acceleration_enabled={settings.get('hw.acceleration_enabled')}")
    print(f"  timer.duration_minutes={settings.get('timer.duration_minutes')}")

    print("\n" + "=" * 60)
    print("Phase B: FFmpeg 环境")
    print("=" * 60)
    ff = locate_ffmpeg()
    print(f"  ffmpeg={ff.ffmpeg}")
    print(f"  ffprobe={ff.ffprobe}")
    print(f"  source={ff.source}, version={ff.version[:60]}...")

    print("\n[hw] 运行时探测硬件编码器...")
    hw = detect_hardware(ff.ffmpeg)
    hw_encoder = hw.preferred
    print(f"      preferred={hw_encoder!r}, encoders_available={hw.encoders}")
    print(f"      gpu={hw.gpu_names[:2]}")

    print("\n" + "=" * 60)
    print("Phase C: 媒体探测 (probe_media 使用 str 路径参数)")
    print("=" * 60)
    info = probe_media(str(ff.ffprobe), str(SRC_MAIN))
    print(f"  duration={info.duration:.2f}s, {info.width}x{info.height}@{info.fps:.2f}")
    print(f"  video={info.has_video}, audio={info.has_audio}, codec_v={info.video_codec}")

    print("\n" + "=" * 60)
    print("Phase D: 渲染队列端到端")
    print("=" * 60)
    bus = EventBus()
    queue = RenderQueue(
        bus=bus, ffmpeg_path=ff.ffmpeg, ffprobe_path=ff.ffprobe, max_concurrency=1,
    )
    queue.start()

    base = dict(
        source_path=str(SRC_MAIN),
        duration=info.duration,
        width=info.width, height=info.height, fps=info.fps,
        has_audio=info.has_audio,
    )
    results: list[tuple[str, bool, dict]] = []

    # Case 1: 纯压缩 (硬件编码器自动选择，当前环境下应为 h264_qsv)
    spec1 = RenderSpec(
        **base,
        output_path=str(OUT_DIR / "case1_compress_hw.mp4"),
        compress=CompressSpec(mode="crf", crf_level="balanced", prefer_hw=True),
        hw_encoder=hw_encoder, hw_enabled=bool(hw_encoder),
    )
    results.append(("case1_compress_hw", *_run_case(queue, "case1_compress_hw", spec1)))

    # Case 2: 纯压缩 libx264 (硬件关闭)
    spec2 = RenderSpec(
        **base,
        output_path=str(OUT_DIR / "case2_compress_libx264.mp4"),
        compress=CompressSpec(mode="crf", crf_level="balanced", prefer_hw=False),
        hw_encoder="", hw_enabled=False,
    )
    results.append(("case2_compress_libx264", *_run_case(queue, "case2_compress_libx264", spec2)))

    # Case 3: 首尾裁剪 + 压缩
    spec3 = RenderSpec(
        **base,
        output_path=str(OUT_DIR / "case3_crop_compress.mp4"),
        crop=CropSpec(head_seconds=5.0, tail_seconds=3.0),
        compress=CompressSpec(mode="crf", crf_level="balanced", prefer_hw=True),
        hw_encoder=hw_encoder, hw_enabled=bool(hw_encoder),
    )
    results.append(("case3_crop_compress", *_run_case(queue, "case3_crop_compress", spec3)))

    # Case 4: 文字水印 + 压缩
    spec4 = RenderSpec(
        **base,
        output_path=str(OUT_DIR / "case4_watermark_compress.mp4"),
        watermark=WatermarkSpec(
            text=TextWatermark(
                text="LessonCut E2E",
                font_file=r"C:\Windows\Fonts\msyh.ttc",
                font_size=32, font_color="white",
                position="bottom_right", margin_x=20, margin_y=20,
                border_width=2, border_color="black",
            ),
        ),
        compress=CompressSpec(mode="crf", crf_level="balanced", prefer_hw=True),
        hw_encoder=hw_encoder, hw_enabled=bool(hw_encoder),
    )
    results.append(("case4_watermark_compress", *_run_case(queue, "case4_watermark_compress", spec4)))

    # Case 5: 合成 intro + main + 压缩
    if SRC_INTRO.is_file():
        intro_info = probe_media(str(ff.ffprobe), str(SRC_INTRO))
        spec5 = RenderSpec(
            **base,
            output_path=str(OUT_DIR / "case5_compose_compress.mp4"),
            compose=ComposeSpec(
                intro_path=str(SRC_INTRO), outro_path="",
                transition="fade", transition_seconds=1.0,
                target_width=info.width, target_height=info.height,
                target_fps=info.fps,
                intro_duration=intro_info.duration, outro_duration=0.0,
            ),
            compress=CompressSpec(mode="crf", crf_level="balanced", prefer_hw=True),
            hw_encoder=hw_encoder, hw_enabled=bool(hw_encoder),
        )
        results.append(("case5_compose_compress", *_run_case(queue, "case5_compose_compress", spec5)))

    queue.shutdown(wait=True)

    # 汇总
    print("\n" + "=" * 60)
    print("E2E 测试汇总")
    print("=" * 60)
    passed = 0
    for name, ok, r in results:
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}: {r['status']}")
        if ok:
            passed += 1
        else:
            print(f"         error={r.get('error') or ''}")
    total = len(results)
    print(f"\n结果: {passed}/{total} 通过")
    return 0 if passed == total else 2


if __name__ == "__main__":
    sys.exit(main())
