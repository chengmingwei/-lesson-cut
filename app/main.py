# -*- coding: utf-8 -*-
"""应用入口。

启动步骤：
1. 初始化日志与配置目录；
2. 加载配置；
3. 装配 OBS 客户端与录制控制器，并把 OBS 事件桥接到前端；
4. 装配 JsApi；
5. 创建 pywebview 窗口, 绑定 index.html 与 js_api；
6. 进入 pywebview 主循环。
"""

from __future__ import annotations

import logging
import sys
from typing import Any, Optional

from .bridge.events import FrontendEmitter
from .bridge.js_api import JsApi
from .config.paths import get_app_paths
from .config.settings import SettingsStore
from .ffmpeg_engine.locator import FFmpegBinaries, locate_ffmpeg
from .ffmpeg_engine.queue import RenderQueue
from .obs.event_bus import EventBus
from .obs.recorder import ObsRecorder
from .obs.ws_client import ObsWebSocketClient
from .timer import TimerConfig, TimerManager
from .timer.reminder import ReminderCenter
from .utils.exceptions import LessonCutError
from .utils.logger import get_logger, init_logging
from .utils.path_utils import get_resource_path

_WINDOW_TITLE: str = "录课快剪 LessonCut"
_WINDOW_WIDTH: int = 960
_WINDOW_HEIGHT: int = 720
_WINDOW_MIN_SIZE: tuple[int, int] = (860, 620)


def _log_level_from_string(name: str) -> int:
    """把配置中的日志级别字符串映射为 logging 常量。"""
    mapping = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
    }
    return mapping.get(str(name).upper(), logging.INFO)


def _wire_event_forwarding(bus: EventBus, emitter: FrontendEmitter) -> None:
    """把关键内部事件转发给前端事件总线。"""
    interesting_prefixes = (
        "obs.", "recorder.", "timer.", "task.", "reminder.", "render.",
    )

    def forwarder(event: str, payload: Any) -> None:
        if event.startswith(interesting_prefixes):
            emitter.emit(event, payload)

    bus.subscribe("*", forwarder)


def _resolve_index_url() -> str:
    """定位前端 index.html 的实际路径（源码/冻结两种模式）。"""
    candidate = get_resource_path("web", "index.html")
    if not candidate.is_file():
        raise LessonCutError(
            "未找到前端资源 web/index.html", code="LC_STARTUP",
            detail={"searched": str(candidate)},
        )
    return candidate.as_uri()


def _build_settings_store() -> SettingsStore:
    """加载配置存储（首次运行会创建 settings.json 默认文件）。"""
    store = SettingsStore()
    store.load()
    return store


def _build_obs_stack(settings: SettingsStore, bus: EventBus) -> tuple[ObsWebSocketClient, ObsRecorder]:
    """构造 OBS 客户端与录制控制器。"""
    client = ObsWebSocketClient(bus)
    client.configure(
        host=str(settings.get("obs.host")),
        port=int(settings.get("obs.port")),
        password=str(settings.get("obs.password")),
    )
    recorder = ObsRecorder(client, bus)
    if bool(settings.get("obs.auto_connect")):
        client.start()
    return client, recorder


def _build_timer_config(settings: SettingsStore) -> TimerConfig:
    """从 settings 中初始化 TimerConfig。"""
    return TimerConfig(
        duration_minutes=int(settings.get("timer.duration_minutes")),
        prewarn_seconds=int(settings.get("timer.prewarn_seconds")),
        on_timeout=str(settings.get("timer.on_timeout")),
        loop_enabled=bool(settings.get("timer.loop_enabled")),
        loop_rest_seconds=int(settings.get("timer.loop_rest_seconds")),
        loop_max_segments=int(settings.get("timer.loop_max_segments")),
    )


def _build_timer_stack(
    settings: SettingsStore,
    bus: EventBus,
    recorder: ObsRecorder,
) -> TimerManager:
    """装配 ReminderCenter + TimerManager 并启动 tick 线程。"""
    reminder = ReminderCenter(bus=bus, settings_provider=settings.snapshot)
    cfg = _build_timer_config(settings)
    manager = TimerManager(
        bus=bus, recorder=recorder, reminder=reminder, config=cfg,
    )
    manager.start_background()
    return manager


def _try_locate_ffmpeg(settings: SettingsStore,
                        log: logging.Logger) -> Optional[FFmpegBinaries]:
    """启动时尝试定位 ffmpeg（失败时记录日志并返回 None，后续调用将延迟报错）。"""
    try:
        custom = settings.get("ffmpeg.custom_path", "") or None
        binaries = locate_ffmpeg(custom)
        log.info(
            "[main] ffmpeg ready source=%s, path=%s",
            binaries.source, binaries.ffmpeg,
        )
        return binaries
    except LessonCutError as exc:
        log.warning(
            "[main] ffmpeg 未就绪, 前端仍可启动但渲染相关功能失效: %s",
            exc.message,
        )
        return None


def main() -> int:
    """程序主入口。

    :returns: 进程退出码 (0 表示正常退出)。
    """
    paths = get_app_paths()
    settings = _build_settings_store()
    init_logging(paths.log_dir, level=_log_level_from_string(settings.get("logging.level")))
    log = get_logger("main")
    log.info("[main] LessonCut 启动, python=%s, platform=%s", sys.version.split()[0], sys.platform)
    log.info("[main] paths.config=%s", paths.config_dir)

    bus = EventBus()
    emitter = FrontendEmitter()
    _wire_event_forwarding(bus, emitter)

    obs_client, recorder = _build_obs_stack(settings, bus)
    timer = _build_timer_stack(settings, bus, recorder)
    ffmpeg_bin = _try_locate_ffmpeg(settings, log)
    render_queue = _build_render_queue(bus, ffmpeg_bin, settings, log)
    api = JsApi(
        settings=settings, obs_client=obs_client,
        recorder=recorder, timer=timer,
        render_queue=render_queue,
    )

    return _run_webview(api, emitter, obs_client, timer, render_queue, log)


def _build_render_queue(
    bus: EventBus,
    ffmpeg_bin: Optional[FFmpegBinaries],
    settings: SettingsStore,
    log: logging.Logger,
) -> RenderQueue:
    """创建并启动渲染队列（PRD 4.2.1 · 并发数从设置读取）。

    若 ffmpeg 未就绪，仍创建队列（提交时报错）。
    """
    from pathlib import Path
    ff_path = ffmpeg_bin.ffmpeg if ffmpeg_bin else Path("ffmpeg")
    fp_path = ffmpeg_bin.ffprobe if ffmpeg_bin else None
    max_conc = int(settings.get("hw.max_concurrency", 1) or 1)
    render_mode = str(settings.get("hw.render_mode", "single_pass") or "single_pass")
    if render_mode != "single_pass":
        log.warning(
            "[main] hw.render_mode=%s 当前版本仅支持 single_pass，已按 single_pass 运行",
            render_mode,
        )
    queue = RenderQueue(
        bus=bus, ffmpeg_path=ff_path, ffprobe_path=fp_path,
        max_concurrency=max_conc,
    )
    queue.start()
    log.info("[main] render queue started, max_concurrency=%d", queue.max_concurrency)
    return queue


def _run_webview(api: JsApi, emitter: FrontendEmitter,
                obs_client: ObsWebSocketClient,
                timer: TimerManager,
                render_queue: RenderQueue,
                log: logging.Logger) -> int:
    """创建 pywebview 窗口并进入主循环。抽出便于单测/主函数各自 <=50 行。"""
    try:
        import webview  # 局部导入, 便于单测桩替换
    except ImportError as exc:  # pragma: no cover - 打包后不会走
        log.error("[main] pywebview 未安装: %s", exc)
        return 2
    index_url = _resolve_index_url()
    log.info("[main] index=%s", index_url)
    window = webview.create_window(
        title=_WINDOW_TITLE,
        url=index_url,
        js_api=api,
        width=_WINDOW_WIDTH,
        height=_WINDOW_HEIGHT,
        min_size=_WINDOW_MIN_SIZE,
        resizable=True,
        background_color="#111418",
        text_select=True,
        confirm_close=False,
    )

    def on_start() -> None:
        emitter.attach_window(window)
        log.info("[main] webview 已就绪")

    try:
        webview.start(func=on_start, gui="edgechromium", debug=False, private_mode=False)
    except Exception as exc:  # noqa: BLE001 - 顶层最后一道防线
        log.exception("[main] webview 主循环崩溃: %s", exc)
        return 1
    finally:
        try:
            timer.shutdown()
        except Exception as exc:  # noqa: BLE001
            log.warning("[main] timer shutdown 报错: %s", exc)
        try:
            render_queue.shutdown(wait=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("[main] render_queue shutdown 报错: %s", exc)
        emitter.detach()
        obs_client.stop()
        log.info("[main] LessonCut 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
