# -*- coding: utf-8 -*-
"""录课快剪 (LessonCut) 顶级包。

包含以下子包：
- ``app.utils``   通用工具（日志、异常、路径）
- ``app.config``  配置持久化与校验
- ``app.obs``     obs-websocket v5 客户端
- ``app.timer``   定时录制管控（阶段 2 交付）
- ``app.ffmpeg_engine`` FFmpeg 单次渲染引擎（阶段 3 交付）
- ``app.bridge``  pywebview 与前端的桥接
- ``app.tests``   pytest 单测与端到端自测
"""

__all__ = ["__version__"]
__version__ = "1.2.0"
