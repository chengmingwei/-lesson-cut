# -*- coding: utf-8 -*-
"""录课快剪自定义异常层次。

所有对外抛出的异常均继承自 :class:`LessonCutError`，
便于上层桥接层统一转成前端可读的错误消息，避免异常泄露到 WebView。
"""

from __future__ import annotations

from typing import Any


class LessonCutError(Exception):
    """录课快剪基础异常。

    :param message: 中文可读错误描述（会透传给前端）。
    :param code:    机器可读错误码（用于前端做条件处理）。
    :param detail:  可选的补充详情字典。
    """

    def __init__(
        self,
        message: str,
        code: str = "LC_ERROR",
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.code: str = code
        self.detail: dict[str, Any] = dict(detail or {})

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典形式，供 pywebview js_api 返回给前端。

        :returns: 包含 ``ok=False`` 与 ``code/message/detail`` 的字典。
        """
        return {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
        }


class ConfigError(LessonCutError):
    """配置读取 / 校验 / 写入异常。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_CONFIG", detail=detail)


class FFmpegNotFoundError(LessonCutError):
    """未定位到 ffmpeg / ffprobe 二进制。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_FFMPEG_NOT_FOUND", detail=detail)


class FFmpegExecutionError(LessonCutError):
    """FFmpeg / ffprobe 执行失败（非零退出码或超时）。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_FFMPEG_EXEC", detail=detail)


class ObsConnectionError(LessonCutError):
    """OBS obs-websocket 连接 / 鉴权 / 断连异常。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_OBS_CONN", detail=detail)


class ObsRequestError(LessonCutError):
    """OBS 请求响应返回非成功状态。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_OBS_REQ", detail=detail)


class IllegalStateError(LessonCutError):
    """状态机非法状态转换（例如未录制时请求暂停）。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_ILLEGAL_STATE", detail=detail)


class ValidationError(LessonCutError):
    """参数校验失败（schema 层）。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_VALIDATION", detail=detail)


class PipelineError(LessonCutError):
    """流水线执行失败（阶段 3 使用）。"""

    def __init__(self, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message, code="LC_PIPELINE", detail=detail)
