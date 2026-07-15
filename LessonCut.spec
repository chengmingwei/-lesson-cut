# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec：将 LessonCut 打包成 onedir 应用。

使用方式：``pyinstaller --clean --noconfirm LessonCut.spec``

产物结构：
- ``build/dist/LessonCut/LessonCut.exe``    主可执行文件
- ``build/dist/LessonCut/_internal/``       Python 运行时与依赖
- ``build/dist/LessonCut/web/``             前端资源
- ``build/dist/LessonCut/ffmpeg/``          静态编译的 ffmpeg/ffprobe
- ``build/dist/LessonCut/resources/``       图标、音频、字体等

Windows 环境依赖：
- ``vendor/ffmpeg/bin/ffmpeg.exe``          由构建前手动放置
- ``resources/app.ico``                     窗口/安装包图标

打包前请先执行 ``pip install -r requirements.txt pyinstaller``。
"""

from __future__ import annotations

import os
from pathlib import Path

# ---- 常量 ----
ROOT: Path = Path(SPECPATH).resolve()  # noqa: F821 - PyInstaller 注入
APP_NAME: str = "LessonCut"
ENTRY: str = str(ROOT / "launcher.py")
ICON: str = str(ROOT / "resources" / "app.ico") if (ROOT / "resources" / "app.ico").exists() else None


def _collect_binaries() -> list[tuple[str, str]]:
    """收集 conda 环境中 PyInstaller 未自动发现的系统 DLL。"""
    items: list[tuple[str, str]] = []
    conda_bin = Path(os.environ.get("CONDA_PREFIX", r"D:\ProgramData\miniconda3")) / "Library" / "bin"
    needed_dlls = [
        "libssl-3-x64.dll", "libcrypto-3-x64.dll",
        "libmpdec-4.dll", "liblzma.dll", "libbz2.dll",
        "libexpat.dll", "ffi.dll",
    ]
    for name in needed_dlls:
        dll = conda_bin / name
        if dll.is_file():
            items.append((str(dll), "."))
    return items


def _collect_datas() -> list[tuple[str, str]]:
    """收集 web/、vendor/ffmpeg/、resources/ 三类静态资源。
    
    :returns: PyInstaller datas 列表 ``(源路径, 打包内目标目录)``。
    """
    items: list[tuple[str, str]] = []
    web_dir = ROOT / "web"
    if web_dir.is_dir():
        items.append((str(web_dir), "web"))
    ff_dir = ROOT / "vendor" / "ffmpeg" / "bin"
    if ff_dir.is_dir():
        # 只收 exe，避免把源码 .txt/.md 一起打进去
        for exe in ff_dir.glob("*.exe"):
            items.append((str(exe), "ffmpeg"))
    res_dir = ROOT / "resources"
    if res_dir.is_dir():
        items.append((str(res_dir), "resources"))
    return items


# ---- 分析 ----
block_cipher = None

a = Analysis(
    [ENTRY],
    pathex=[str(ROOT)],
    binaries=_collect_binaries(),
    datas=_collect_datas(),
    hiddenimports=[
        "websockets.legacy",
        "websockets.legacy.client",
        "pystray._win32",
        "PIL._tkinter_finder",
        "webview.platforms.edgechromium",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "unittest", "test", "pydoc_data",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
    version=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
