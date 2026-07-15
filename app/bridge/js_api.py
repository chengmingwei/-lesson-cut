# -*- coding: utf-8 -*-
"""暴露给前端 JS 的 Python 方法集合。

pywebview 会把 :class:`JsApi` 实例的**公共方法**（不以 ``_`` 开头）
自动注入到前端 ``window.pywebview.api.*`` 命名空间下，
前端调用返回的 Promise 会以本函数的 return value 兑现（成功）
或以异常消息兑现（失败）。

为避免异常泄漏到 WebView Console，所有方法在最外层用
:func:`_wrap` 装饰器统一转成 ``{ok, data}`` / ``{ok:false, code, message}`` 结构。
"""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, Optional

from ..config.settings import SettingsStore
from ..ffmpeg_engine.hw_detector import HardwareInfo, detect_hardware
from ..ffmpeg_engine.locator import FFmpegBinaries, locate_ffmpeg
from ..ffmpeg_engine.probe import probe_media
from ..ffmpeg_engine.queue import RenderQueue
from ..ffmpeg_engine.spec import (
    ComposeSpec, CompressSpec, CropSpec, ImageWatermark, RenderSpec,
    SilenceSpec, TextWatermark, WatermarkSpec,
)
from ..obs.recorder import ObsRecorder
from ..obs.ws_client import ObsWebSocketClient
from ..timer import TimerManager
from ..utils.exceptions import LessonCutError
from ..utils.logger import get_logger

_LOG = get_logger("bridge.jsapi")


def _wrap(func: Callable[..., Any]) -> Callable[..., Any]:
    """统一把返回值和异常包装成 ``{ok, ...}`` 结构。"""

    @wraps(func)
    def wrapper(self: "JsApi", *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            result = func(self, *args, **kwargs)
            return {"ok": True, "data": result}
        except LessonCutError as exc:
            _LOG.warning("[jsapi] %s 失败, code=%s, msg=%s", func.__name__, exc.code, exc.message)
            return exc.to_dict()
        except Exception as exc:  # noqa: BLE001
            _LOG.exception("[jsapi] %s 未捕获异常", func.__name__)
            return {"ok": False, "code": "LC_UNEXPECTED",
                    "message": f"内部错误: {exc}", "detail": {}}

    return wrapper


class JsApi:
    """pywebview JS API 门面。

    所有 UI 操作最终都通过本类的方法到达 Python 侧，避免前后端多套通信协议。
    """

    def __init__(
        self,
        settings: SettingsStore,
        obs_client: ObsWebSocketClient,
        recorder: ObsRecorder,
        timer: TimerManager,
        render_queue: RenderQueue,
    ) -> None:
        """构造函数。

        :param settings:     全局设置存储。
        :param obs_client:   OBS 客户端。
        :param recorder:     录制控制器。
        :param timer:        定时录制状态机。
        :param render_queue: FFmpeg 单次渲染串行队列。
        """
        self._settings = settings
        self._obs = obs_client
        self._recorder = recorder
        self._timer = timer
        self._render_queue = render_queue
        # 缓存最近一次 FFmpeg 定位结果与硬件矩阵, 避免每次 UI 刷新都重复探测
        self._ffmpeg: Optional[FFmpegBinaries] = None
        self._hw: Optional[HardwareInfo] = None

    # ------------------------------------------------------------------
    # 应用信息
    # ------------------------------------------------------------------
    @_wrap
    def app_info(self) -> dict[str, Any]:
        """返回应用元信息（供前端启动页展示）。"""
        from .. import __version__
        return {
            "name": "LessonCut",
            "version": __version__,
            "stage": "phase-1",
        }

    # ------------------------------------------------------------------
    # 设置
    # ------------------------------------------------------------------
    @_wrap
    def get_settings(self) -> dict[str, Any]:
        """返回全部设置字典。"""
        return self._settings.snapshot()

    @_wrap
    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        """合并更新设置并返回归一化后的完整字典。"""
        if not isinstance(patch, dict):
            raise LessonCutError("参数必须是对象", code="LC_VALIDATION")
        return self._settings.update(patch)

    @_wrap
    def reset_settings(self) -> dict[str, Any]:
        """重置为默认设置。"""
        return self._settings.reset_to_default()

    # ------------------------------------------------------------------
    # FFmpeg 环境
    # ------------------------------------------------------------------
    @_wrap
    def get_ffmpeg_info(self, force_refresh: bool = False) -> dict[str, Any]:
        """定位 ffmpeg / ffprobe 并返回信息。

        :param force_refresh: True 表示忽略缓存重新定位。
        """
        if force_refresh or self._ffmpeg is None:
            custom = self._settings.get("ffmpeg.custom_path", "") or None
            self._ffmpeg = locate_ffmpeg(custom)
        return self._ffmpeg.to_dict()

    @_wrap
    def get_hardware_info(self, force_refresh: bool = False) -> dict[str, Any]:
        """探测硬件加速矩阵。"""
        if force_refresh or self._hw is None or self._ffmpeg is None:
            if force_refresh or self._ffmpeg is None:
                custom = self._settings.get("ffmpeg.custom_path", "") or None
                self._ffmpeg = locate_ffmpeg(custom)
            self._hw = detect_hardware(self._ffmpeg.ffmpeg)
        return self._hw.to_dict()

    # ------------------------------------------------------------------
    # OBS 连接与录制控制
    # ------------------------------------------------------------------
    @_wrap
    def obs_status(self) -> dict[str, Any]:
        """返回 OBS 连接状态与最新录制状态（若已连接）。"""
        connected = self._obs.is_connected
        result: dict[str, Any] = {
            "connected": connected,
            "host": self._settings.get("obs.host"),
            "port": self._settings.get("obs.port"),
        }
        if connected:
            try:
                result["record"] = self._recorder.get_status().to_dict()
            except LessonCutError as exc:
                result["record_error"] = exc.to_dict()
        return result

    @_wrap
    def obs_reconnect(self, host: Optional[str] = None,
                      port: Optional[int] = None,
                      password: Optional[str] = None) -> dict[str, Any]:
        """按最新设置或传入参数重连 OBS。"""
        target_host = host if host is not None else self._settings.get("obs.host")
        target_port = port if port is not None else int(self._settings.get("obs.port"))
        target_pwd = password if password is not None else self._settings.get("obs.password")
        # 若传参与设置不同, 顺手落盘, 避免下次启动又用旧值
        patch = self._diff_conn_patch(host, port, password)
        if patch:
            self._settings.update(patch)
        self._obs.stop()
        self._obs.configure(target_host, target_port, target_pwd)
        self._obs.start()
        return {"connecting": True, "host": target_host, "port": target_port}

    @_wrap
    def obs_record_start(self) -> dict[str, Any]:
        """开始录制。"""
        return self._recorder.start().to_dict()

    @_wrap
    def obs_record_stop(self) -> dict[str, Any]:
        """停止录制。"""
        return self._recorder.stop().to_dict()

    @_wrap
    def obs_record_pause(self) -> dict[str, Any]:
        """暂停录制。"""
        return self._recorder.pause().to_dict()

    @_wrap
    def obs_record_resume(self) -> dict[str, Any]:
        """恢复录制。"""
        return self._recorder.resume().to_dict()

    @_wrap
    def obs_record_directory(self) -> dict[str, Any]:
        """查询 OBS 输出目录。"""
        return {"directory": self._recorder.get_record_directory()}

    # ------------------------------------------------------------------
    # 定时录制控制（PRD 4.1）
    # ------------------------------------------------------------------
    @_wrap
    def timer_snapshot(self) -> dict[str, Any]:
        """获取当前定时器快照（前端首次挂载/接管 UI 时使用）。"""
        return self._timer.snapshot().to_dict()

    @_wrap
    def timer_configure(self, patch: dict[str, Any]) -> dict[str, Any]:
        """更新定时器参数，返回归一化后的 config 。

        :param patch: 包含 timer.* / reminder.* / on_timeout 等字段的字典。
        """
        if not isinstance(patch, dict):
            raise LessonCutError("参数必须是对象", code="LC_VALIDATION")
        clean = _extract_timer_patch(patch)
        merged = self._timer.configure(clean)
        settings_patch = _timer_patch_to_settings(clean)
        if settings_patch:
            self._settings.update(settings_patch)
        return _timer_config_dict(merged)

    @_wrap
    def timer_start(self) -> dict[str, Any]:
        """启动录制（IDLE -> RECORDING）。"""
        return self._timer.start().to_dict()

    @_wrap
    def timer_pause(self) -> dict[str, Any]:
        """暂停当前录制段。"""
        return self._timer.pause().to_dict()

    @_wrap
    def timer_resume(self) -> dict[str, Any]:
        """恢复暂停中的录制。"""
        return self._timer.resume().to_dict()

    @_wrap
    def timer_stop(self) -> dict[str, Any]:
        """停止当前录制段并回 IDLE。"""
        return self._timer.stop().to_dict()

    @_wrap
    def timer_end_session(self) -> dict[str, Any]:
        """结束本次课程并导出（转 FINISHED）。"""
        return self._timer.end_session().to_dict()

    @_wrap
    def timer_reset(self) -> dict[str, Any]:
        """从 FINISHED/IDLE 复位为可再次 start 的初始态。"""
        return self._timer.reset().to_dict()

    # ------------------------------------------------------------------
    # FFmpeg 单次渲染引擎（PRD 4.2）
    # ------------------------------------------------------------------
    @_wrap
    def probe_file(self, path: str) -> dict[str, Any]:
        """用 ffprobe 探测媒体信息（供前端展示与自动填充 spec）。

        :param path: 媒体文件绝对路径。
        :returns:    :class:`MediaInfo` 的字典表示。
        """
        if not isinstance(path, str) or not path:
            raise LessonCutError("path 不能为空", code="LC_VALIDATION")
        ff = self._ensure_ffmpeg()
        info = probe_media(ff.ffprobe, path)
        return info.to_dict()

    @_wrap
    def pick_file(self, mode: str = "open",
                  file_types: Optional[list[str]] = None,
                  save_filename: str = "") -> dict[str, Any]:
        """调用 pywebview create_file_dialog 弹出文件选择框。

        :param mode:          ``open`` / ``save`` / ``folder``。
        :param file_types:    形如 ``["Video files (*.mp4;*.mkv)", "All files (*.*)"]``。
        :param save_filename: 保存模式的默认文件名。
        """
        return _invoke_file_dialog(mode, file_types, save_filename)

    @_wrap
    def render_submit(self, spec_dict: dict[str, Any],
                      title: str = "") -> dict[str, Any]:
        """提交一次单次渲染任务，入队并立即返回任务快照。"""
        if not isinstance(spec_dict, dict):
            raise LessonCutError("spec 必须是对象", code="LC_VALIDATION")
        spec = self._spec_from_dict(spec_dict)
        task = self._render_queue.submit(spec, title=title or "")
        return task.to_dict()

    @_wrap
    def render_cancel(self, task_id: str) -> dict[str, Any]:
        """取消一个任务（PENDING/PAUSED 直接置 CANCELED，RUNNING 中断子进程）。"""
        ok = self._render_queue.cancel(str(task_id))
        return {"canceled": ok, "task_id": task_id}

    @_wrap
    def render_pause(self, task_id: str) -> dict[str, Any]:
        """暂停一个 PENDING 任务（PRD 4.2.1 队列可暂停/取消/删除）。

        :param task_id: 任务 id。
        :returns:       ``{paused: bool, task_id: str}``。
        """
        ok = self._render_queue.pause(str(task_id))
        return {"paused": ok, "task_id": task_id}

    @_wrap
    def render_resume(self, task_id: str) -> dict[str, Any]:
        """恢复一个 PAUSED 任务重新入队。"""
        ok = self._render_queue.resume(str(task_id))
        return {"resumed": ok, "task_id": task_id}

    @_wrap
    def render_remove(self, task_id: str) -> dict[str, Any]:
        """从历史列表删除一个已终结任务。"""
        ok = self._render_queue.remove(str(task_id))
        return {"removed": ok, "task_id": task_id}

    @_wrap
    def render_snapshot(self) -> list[dict[str, Any]]:
        """获取全部渲染任务快照（前端首次挂载队列组件时使用）。"""
        return self._render_queue.snapshot()

    @_wrap
    def render_task(self, task_id: str) -> Optional[dict[str, Any]]:
        """按 id 获取单个任务快照。"""
        return self._render_queue.get(str(task_id))

    @_wrap
    def open_output_dir(self, path: str) -> dict[str, Any]:
        """在 Windows 资源管理器中打开成品文件所在目录（PRD 5.1 一键打开）。

        :param path: 文件绝对路径或目录路径；文件时用 ``explorer /select`` 高亮，
                     目录时直接 ``os.startfile``。
        :returns:    ``{opened: True, target: str}``。
        """
        return _open_in_explorer(path)

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _diff_conn_patch(self, host: Optional[str], port: Optional[int],
                        password: Optional[str]) -> dict[str, Any]:
        """构造需要落盘的连接参数增量, 无变更返回空字典。"""
        patch: dict[str, Any] = {}
        if host is not None and host != self._settings.get("obs.host"):
            patch["obs.host"] = host
        if port is not None and int(port) != int(self._settings.get("obs.port")):
            patch["obs.port"] = int(port)
        if password is not None and password != self._settings.get("obs.password"):
            patch["obs.password"] = password
        return patch

    def _ensure_ffmpeg(self) -> FFmpegBinaries:
        """确保已完成 ffmpeg 定位；若未定位则先进行一次探测。"""
        if self._ffmpeg is None:
            custom = self._settings.get("ffmpeg.custom_path", "") or None
            self._ffmpeg = locate_ffmpeg(custom)
        return self._ffmpeg

    def _spec_from_dict(self, payload: dict[str, Any]) -> RenderSpec:
        """将前端提交的 JSON 反序列化为 :class:`RenderSpec`。

        前端需包含 ``source_path`` 与 ``output_path``；其他元信息若未提供，
        后端自动调用 ffprobe 回填 duration/分辨率/fps/有无音频。
        """
        source = str(payload.get("source_path") or "").strip()
        output = str(payload.get("output_path") or "").strip()
        if not source or not output:
            raise LessonCutError("source_path/output_path 必填", code="LC_VALIDATION")
        media = self._probe_source_for_spec(source, payload)
        settings_snap = self._settings.snapshot()
        hw_enabled = bool(settings_snap.get("hw.acceleration_enabled", True))
        hw_encoder = self._detect_hw_encoder(hw_enabled)
        font_file = str(settings_snap.get("ffmpeg.font_file", ""))
        spec = RenderSpec(
            source_path=source,
            output_path=output,
            duration=float(payload.get("duration") or media["duration"]),
            width=int(payload.get("width") or media["width"]),
            height=int(payload.get("height") or media["height"]),
            fps=float(payload.get("fps") or media["fps"]),
            has_audio=bool(payload.get("has_audio", media["has_audio"])),
            crop=_dict_to_crop(payload.get("crop")),
            silence=_dict_to_silence(payload.get("silence")),
            compose=self._dict_to_compose(payload.get("compose")),
            watermark=_dict_to_watermark(payload.get("watermark"), font_file),
            compress=_dict_to_compress(payload.get("compress")),
            hw_encoder=hw_encoder,
            hw_enabled=hw_enabled,
            font_file=font_file,
        )
        return spec

    def _probe_source_for_spec(self, source: str,
                              payload: dict[str, Any]) -> dict[str, Any]:
        """按需探测源文件元信息（前端已传就省一次 IO）。"""
        need_probe = any(
            payload.get(k) in (None, 0, 0.0, "")
            for k in ("duration", "width", "height", "fps")
        )
        if not need_probe:
            return {
                "duration": float(payload.get("duration", 0.0)),
                "width": int(payload.get("width", 0)),
                "height": int(payload.get("height", 0)),
                "fps": float(payload.get("fps", 0.0)),
                "has_audio": bool(payload.get("has_audio", True)),
            }
        ff = self._ensure_ffmpeg()
        info = probe_media(ff.ffprobe, source)
        return {
            "duration": info.duration, "width": info.width,
            "height": info.height, "fps": info.fps,
            "has_audio": info.has_audio,
        }

    def _detect_hw_encoder(self, hw_enabled: bool) -> str:
        """确定本次渲染使用的硬件编码器（若开启且探测到）。"""
        if not hw_enabled:
            return ""
        try:
            if self._hw is None:
                ff = self._ensure_ffmpeg()
                self._hw = detect_hardware(ff.ffmpeg)
            return self._hw.preferred or ""
        except LessonCutError:
            return ""

    def _dict_to_compose(self, payload: Optional[dict[str, Any]]) -> Optional[ComposeSpec]:
        """反序列化 compose（需对 intro/outro 跟踪 ffprobe）。"""
        if not payload or not (payload.get("intro_path") or payload.get("outro_path")):
            return None
        intro = str(payload.get("intro_path") or "")
        outro = str(payload.get("outro_path") or "")
        intro_dur = float(payload.get("intro_duration") or 0.0)
        outro_dur = float(payload.get("outro_duration") or 0.0)
        if intro and intro_dur <= 0:
            intro_dur = self._probe_dur_safe(intro)
        if outro and outro_dur <= 0:
            outro_dur = self._probe_dur_safe(outro)
        return ComposeSpec(
            intro_path=intro, outro_path=outro,
            transition=str(payload.get("transition", "fade")),
            transition_seconds=float(payload.get("transition_seconds", 1.0)),
            target_width=int(payload.get("target_width", 1920)),
            target_height=int(payload.get("target_height", 1080)),
            target_fps=float(payload.get("target_fps", 30.0)),
            intro_duration=intro_dur,
            outro_duration=outro_dur,
        )

    def _probe_dur_safe(self, path: str) -> float:
        """安全探测时长，失败时抛出 LessonCutError 以便前端展示。"""
        ff = self._ensure_ffmpeg()
        info = probe_media(ff.ffprobe, path)
        return info.duration


# ------------------------------------------------------------------
# 定时器参数映射工具（JsApi 与 SettingsStore 之间的适配层）
# ------------------------------------------------------------------
_TIMER_ALLOWED_KEYS: frozenset[str] = frozenset({
    "duration_minutes", "prewarn_seconds", "on_timeout",
    "loop_enabled", "loop_rest_seconds", "loop_max_segments",
})


def _extract_timer_patch(payload: dict[str, Any]) -> dict[str, Any]:
    """只保留 TimerConfig 允许的字段, 忽略其他无关键。"""
    return {k: v for k, v in payload.items() if k in _TIMER_ALLOWED_KEYS and v is not None}


def _timer_patch_to_settings(patch: dict[str, Any]) -> dict[str, Any]:
    """把 TimerConfig 字段映射到 settings.json 中带前缀的 timer.* key。"""
    return {f"timer.{k}": v for k, v in patch.items()}


def _timer_config_dict(cfg: Any) -> dict[str, Any]:
    """把 :class:`TimerConfig` 实例转平坤 dict。"""
    return {
        "duration_minutes": cfg.duration_minutes,
        "prewarn_seconds": cfg.prewarn_seconds,
        "on_timeout": cfg.on_timeout,
        "loop_enabled": cfg.loop_enabled,
        "loop_rest_seconds": cfg.loop_rest_seconds,
        "loop_max_segments": cfg.loop_max_segments,
    }


# ------------------------------------------------------------------
# 渲染 spec 反序列化工具（JsApi 与前端 JSON 之间的适配层）
# ------------------------------------------------------------------


def _dict_to_crop(payload: Optional[dict[str, Any]]) -> Optional[CropSpec]:
    """反序列化裁剪参数；全部字段为 0/空则返回 None。"""
    if not payload:
        return None
    head = float(payload.get("head_seconds") or 0.0)
    tail = float(payload.get("tail_seconds") or 0.0)
    region_raw = payload.get("region") or None
    region: Optional[tuple[int, int, int, int]] = None
    if isinstance(region_raw, (list, tuple)) and len(region_raw) == 4:
        region = tuple(int(v) for v in region_raw)  # type: ignore[assignment]
    if head <= 0 and tail <= 0 and region is None:
        return None
    return CropSpec(head_seconds=head, tail_seconds=tail, region=region)


def _dict_to_silence(payload: Optional[dict[str, Any]]) -> Optional[SilenceSpec]:
    """反序列化静音切除参数（enabled=false 时返 None）。"""
    if not payload or not payload.get("enabled", False):
        return None
    return SilenceSpec(
        noise_db=float(payload.get("noise_db", -30.0)),
        duration_seconds=float(payload.get("duration_seconds", 3.0)),
        ranges=[],
    )


def _dict_to_watermark(payload: Optional[dict[str, Any]],
                       default_font: str) -> Optional[WatermarkSpec]:
    """反序列化水印参数；图片/文字至少存在一个才返回对象。"""
    if not payload:
        return None
    image_raw = payload.get("image") or None
    text_raw = payload.get("text") or None
    image = _dict_to_image_wm(image_raw)
    text = _dict_to_text_wm(text_raw, default_font)
    if image is None and text is None:
        return None
    return WatermarkSpec(image=image, text=text)


def _dict_to_image_wm(payload: Optional[dict[str, Any]]) -> Optional[ImageWatermark]:
    """内部工具：图片水印字典→dataclass。"""
    if not payload or not payload.get("path"):
        return None
    return ImageWatermark(
        path=str(payload["path"]),
        opacity=float(payload.get("opacity", 0.8)),
        scale=float(payload.get("scale", 0.4)),
        position=str(payload.get("position", "bottom_right")),
        margin_x=int(payload.get("margin_x", 20)),
        margin_y=int(payload.get("margin_y", 20)),
    )


def _dict_to_text_wm(payload: Optional[dict[str, Any]],
                     default_font: str) -> Optional[TextWatermark]:
    """内部工具：文字水印字典→dataclass（自动回填全局字体）。"""
    if not payload or not payload.get("text"):
        return None
    return TextWatermark(
        text=str(payload["text"]),
        font_file=str(payload.get("font_file") or default_font or ""),
        font_size=int(payload.get("font_size", 24)),
        font_color=str(payload.get("font_color", "white")),
        position=str(payload.get("position", "bottom_left")),
        margin_x=int(payload.get("margin_x", 20)),
        margin_y=int(payload.get("margin_y", 20)),
        border_width=int(payload.get("border_width", 2)),
        border_color=str(payload.get("border_color", "black")),
    )


def _dict_to_compress(payload: Optional[dict[str, Any]]) -> Optional[CompressSpec]:
    """反序列化压缩参数（enabled=false 时返 None）。"""
    if not payload or not payload.get("enabled", True):
        return None
    return CompressSpec(
        mode=str(payload.get("mode", "crf")),  # type: ignore[arg-type]
        crf_level=str(payload.get("crf_level", "balanced")),  # type: ignore[arg-type]
        target_size_mb=float(payload.get("target_size_mb", 0.0)),
        audio_bitrate=int(payload.get("audio_bitrate", 128)),
        prefer_hw=bool(payload.get("prefer_hw", True)),
    )


def _invoke_file_dialog(mode: str, file_types: Optional[list[str]],
                        save_filename: str) -> dict[str, Any]:
    """调用 pywebview 的 create_file_dialog 完成文件/文件夹选择。

    :returns: ``{"paths": ["..."], "path": "..."}``。
    """
    try:
        import webview  # 局部导入, 便于单测桂替换
    except ImportError as exc:  # pragma: no cover
        raise LessonCutError("pywebview 未安装", code="LC_STARTUP") from exc
    if not webview.windows:
        raise LessonCutError("窗口尚未就绪", code="LC_STARTUP")
    window = webview.windows[0]
    dialog_type = _map_dialog_type(webview, mode)
    result = window.create_file_dialog(
        dialog_type=dialog_type,
        allow_multiple=False,
        save_filename=save_filename or "",
        file_types=tuple(file_types) if file_types else (),
    )
    if result is None:
        return {"paths": [], "path": ""}
    paths = list(result) if isinstance(result, (list, tuple)) else [str(result)]
    return {"paths": paths, "path": paths[0] if paths else ""}


def _open_in_explorer(path: str) -> dict[str, Any]:
    """在 Windows 资源管理器中打开或高亮目标路径。

    :param path: 文件或目录路径（可以不存在，会退化到父目录）。
    :returns:    ``{opened, target}`` 字典。
    :raises LessonCutError: 参数为空或无法定位到任何可打开目录。
    """
    import os
    import subprocess
    import sys
    from pathlib import Path as _P
    raw = (path or "").strip()
    if not raw:
        raise LessonCutError("path 不能为空", code="LC_VALIDATION")
    target = _P(raw)
    if target.is_file():
        chosen = target
        select = True
    elif target.is_dir():
        chosen = target
        select = False
    else:
        parent = target.parent
        if not parent.exists():
            raise LessonCutError(f"路径不存在: {raw}", code="LC_VALIDATION")
        chosen = parent
        select = False
    _LOG.info("[jsapi] open_output_dir target=%s select=%s", chosen, select)
    if sys.platform.startswith("win"):
        if select and chosen.is_file():
            subprocess.Popen(["explorer", "/select,", str(chosen)])
        else:
            os.startfile(str(chosen))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":  # pragma: no cover
        subprocess.Popen(["open", str(chosen)])
    else:  # pragma: no cover
        subprocess.Popen(["xdg-open", str(chosen)])
    return {"opened": True, "target": str(chosen)}


def _map_dialog_type(webview_mod: Any, mode: str) -> Any:
    """将前端 mode 映射为 pywebview 的 dialog 枚举。"""
    mapping = {
        "open": webview_mod.OPEN_DIALOG,
        "save": webview_mod.SAVE_DIALOG,
        "folder": webview_mod.FOLDER_DIALOG,
    }
    if mode not in mapping:
        raise LessonCutError(f"未知的文件对话模式: {mode}", code="LC_VALIDATION")
    return mapping[mode]
