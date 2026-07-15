# -*- coding: utf-8 -*-
"""前端桥接子包。

- ``js_api``  暴露给前端 JS 的 Python 方法集合（``window.pywebview.api``）
- ``events``  Python 主动向前端推事件的辅助类
"""

from .events import FrontendEmitter
from .js_api import JsApi

__all__ = ["JsApi", "FrontendEmitter"]
