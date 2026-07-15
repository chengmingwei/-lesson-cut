# -*- coding: utf-8 -*-
"""全局设置 Schema 与手写校验。

刻意不引入 pydantic / jsonschema，保持零额外依赖并让 PyInstaller 打包体积最小。
每个字段声明：
- ``type``  基础类型（"str" / "int" / "float" / "bool"）。
- ``choices`` 可选，枚举取值集合。
- ``min/max`` 可选，数值取值区间。
- ``default`` 默认值。
- ``desc``    中文说明。
"""

from __future__ import annotations

from typing import Any, Mapping

from ..utils.exceptions import ValidationError

# ============================================================
# Schema 定义
# 顶层 key 采用点号分级，读写时会转换成嵌套字典结构。
# ============================================================
SETTINGS_SCHEMA: dict[str, dict[str, Any]] = {
    # ---------- 定时录制管控（PRD 4.1） ----------
    "timer.duration_minutes": {
        "type": "int", "min": 1, "max": 180, "default": 15,
        "desc": "单段录制时长(分钟)",
    },
    "timer.prewarn_seconds": {
        "type": "int", "choices": [0, 10, 30, 60, 120], "default": 60,
        "desc": "预告提醒剩余秒数(0=关闭)",
    },
    "timer.on_timeout": {
        "type": "str",
        "choices": ["remind_only", "auto_pause", "auto_stop"],
        "default": "auto_pause",
        "desc": "到时动作",
    },
    "timer.loop_enabled": {
        "type": "bool", "default": False, "desc": "是否启用循环分段录制",
    },
    "timer.loop_rest_seconds": {
        "type": "int", "min": 10, "max": 3600, "default": 300,
        "desc": "循环分段间隔休息(秒)",
    },
    "timer.loop_max_segments": {
        "type": "int", "min": 1, "max": 100, "default": 8,
        "desc": "最大分段数",
    },

    # ---------- 提醒方式（PRD 4.3.1） ----------
    "reminder.light_enabled": {
        "type": "bool", "default": True, "desc": "启用轻提醒(浮层)",
    },
    "reminder.strong_enabled": {
        "type": "bool", "default": True, "desc": "启用强提醒(模态)",
    },
    "reminder.system_toast": {
        "type": "bool", "default": True, "desc": "启用 Windows 系统通知",
    },
    "reminder.sound_enabled": {
        "type": "bool", "default": True, "desc": "启用提示音",
    },
    "reminder.sound_file": {
        "type": "str", "default": "", "desc": "自定义提示音 wav 路径(空=系统默认)",
    },

    # ---------- 输出路径与命名（PRD 4.3.1） ----------
    "output.root_dir": {
        "type": "str", "default": "", "desc": "成品输出根目录(空=用户视频/LessonCut)",
    },
    "output.naming_template": {
        "type": "str", "default": "{date}_{title}_{index}",
        "desc": "文件命名模板(支持 {date}/{time}/{index}/{duration}/{title}/{session})",
    },
    "output.archive_by_date": {
        "type": "bool", "default": True, "desc": "按日期自动归档到子目录",
    },

    # ---------- 硬件加速（PRD 4.3.2） ----------
    "hw.acceleration_enabled": {
        "type": "bool", "default": True, "desc": "启用显卡硬件加速编码",
    },
    "hw.render_mode": {
        "type": "str",
        "choices": ["single_pass", "serial"],
        "default": "single_pass",
        "desc": "渲染模式(单次高效渲染/串行分步)",
    },
    "hw.max_concurrency": {
        "type": "int", "min": 1, "max": 4, "default": 1,
        "desc": "最大并发任务数",
    },

    # ---------- FFmpeg 环境 ----------
    "ffmpeg.custom_path": {
        "type": "str", "default": "",
        "desc": "自定义 ffmpeg.exe 路径(空=使用内置 vendor)",
    },
    "ffmpeg.font_file": {
        "type": "str", "default": r"C:\Windows\Fonts\msyh.ttc",
        "desc": "drawtext 使用的字体文件路径",
    },

    # ---------- OBS 连接 ----------
    "obs.host": {
        "type": "str", "default": "127.0.0.1", "desc": "obs-websocket 主机",
    },
    "obs.port": {
        "type": "int", "min": 1, "max": 65535, "default": 4455,
        "desc": "obs-websocket 端口",
    },
    "obs.password": {
        "type": "str", "default": "", "desc": "obs-websocket 密码",
    },
    "obs.auto_connect": {
        "type": "bool", "default": True, "desc": "启动时自动连接 OBS",
    },

    # ---------- 日志 ----------
    "logging.level": {
        "type": "str",
        "choices": ["DEBUG", "INFO", "WARNING", "ERROR"],
        "default": "INFO",
        "desc": "日志级别",
    },
}


def _default_settings_from_schema() -> dict[str, Any]:
    """由 SCHEMA 生成扁平默认字典。"""
    return {key: spec["default"] for key, spec in SETTINGS_SCHEMA.items()}


DEFAULT_SETTINGS: dict[str, Any] = _default_settings_from_schema()


def _validate_type(key: str, value: Any, expected: str) -> Any:
    """将 value 校验并归一化为目标类型。

    :raises ValidationError: 类型不匹配。
    """
    type_table: dict[str, tuple[type, ...]] = {
        "str": (str,),
        "int": (int,),
        "float": (int, float),
        "bool": (bool,),
    }
    if expected not in type_table:
        raise ValidationError(f"schema 声明未知类型: {expected}", detail={"key": key})
    if expected == "bool" and not isinstance(value, bool):
        raise ValidationError(f"字段 {key} 需要布尔类型", detail={"got": type(value).__name__})
    if not isinstance(value, type_table[expected]):
        raise ValidationError(
            f"字段 {key} 类型不匹配, 期望 {expected}",
            detail={"got": type(value).__name__},
        )
    if expected == "float":
        return float(value)
    return value


def _validate_range(key: str, value: Any, spec: Mapping[str, Any]) -> None:
    """校验数值范围与枚举取值。

    :raises ValidationError: 越界或不在 choices 内。
    """
    if "choices" in spec and value not in spec["choices"]:
        raise ValidationError(
            f"字段 {key} 取值不合法",
            detail={"value": value, "choices": spec["choices"]},
        )
    if "min" in spec and value < spec["min"]:
        raise ValidationError(
            f"字段 {key} 低于最小值 {spec['min']}",
            detail={"value": value},
        )
    if "max" in spec and value > spec["max"]:
        raise ValidationError(
            f"字段 {key} 高于最大值 {spec['max']}",
            detail={"value": value},
        )


def validate_settings(payload: Mapping[str, Any]) -> dict[str, Any]:
    """对整体设置字典做全字段校验，返回归一化后的浅拷贝。

    - 未知字段直接丢弃并在日志里给出提示（由上层完成）。
    - 缺失字段填充默认值。
    - 类型/范围/枚举错误抛 :class:`ValidationError`。

    :param payload: 用户提交或磁盘加载的原始字典。
    :returns:       归一化后的完整字典（key 与 SCHEMA 一致）。
    :raises ValidationError: 任何字段校验失败。
    """
    result: dict[str, Any] = {}
    for key, spec in SETTINGS_SCHEMA.items():
        if key in payload and payload[key] is not None:
            typed = _validate_type(key, payload[key], spec["type"])
            _validate_range(key, typed, spec)
            result[key] = typed
        else:
            result[key] = spec["default"]
    return result
