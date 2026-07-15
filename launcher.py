# -*- coding: utf-8 -*-
"""PyInstaller 打包入口。

此文件作为顶层脚本运行，使 app 包的相对导入正常工作。
"""
import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
