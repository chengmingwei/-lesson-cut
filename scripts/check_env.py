# -*- coding: utf-8 -*-
"""开发期辅助脚本：环境自检。

用法：``python scripts/check_env.py``

检测项：
1. Python 版本 ≥ 3.10；
2. pywebview / websockets 等关键依赖是否已安装；
3. Windows 平台 Edge WebView2 Runtime 注册表键是否存在；
4. vendor/ffmpeg/bin/ 或 PATH 是否可以定位到 ffmpeg 与 ffprobe；
5. 尝试运行 ``ffmpeg -version`` 并输出首行。

结果以易读的分组打印, 非零退出码表示存在阻断性问题。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


CHECK_MARK = "[OK]"
FAIL_MARK = "[FAIL]"
WARN_MARK = "[WARN]"


def _print(status: str, message: str) -> None:
    print(f"{status:<6}{message}")


def check_python() -> bool:
    """检查 Python 版本 (>= 3.10)。"""
    ok = sys.version_info >= (3, 10)
    _print(CHECK_MARK if ok else FAIL_MARK, f"Python {sys.version.split()[0]}")
    return ok


def check_imports() -> bool:
    """检查关键第三方依赖是否可导入。"""
    packages = ("webview", "websockets")
    all_ok = True
    for name in packages:
        try:
            __import__(name)
            _print(CHECK_MARK, f"import {name}")
        except ImportError as exc:  # noqa: PERF203
            all_ok = False
            _print(FAIL_MARK, f"import {name} 失败: {exc}")
    return all_ok


def check_webview2_runtime() -> bool:
    """在 Windows 上检查 Edge WebView2 Runtime。"""
    if not sys.platform.startswith("win"):
        _print(WARN_MARK, "非 Windows 平台, 跳过 WebView2 检测")
        return True
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        _print(WARN_MARK, "winreg 不可用, 跳过 WebView2 检测")
        return True
    keys = (
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (winreg.HKEY_CURRENT_USER,
         r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
    )
    for hive, path in keys:
        try:
            with winreg.OpenKey(hive, path):
                _print(CHECK_MARK, f"WebView2 Runtime 已安装 ({path})")
                return True
        except OSError:
            continue
    _print(FAIL_MARK, "未检测到 WebView2 Runtime; 请安装 Microsoft Edge WebView2 Evergreen")
    return False


def check_ffmpeg() -> bool:
    """尝试通过 locator 定位并版本自检 ffmpeg。"""
    try:
        from app.ffmpeg_engine.locator import locate_ffmpeg
    except Exception as exc:  # noqa: BLE001
        _print(FAIL_MARK, f"无法加载 locator: {exc}")
        return False
    try:
        info = locate_ffmpeg(None)
    except Exception as exc:  # noqa: BLE001
        _print(FAIL_MARK, f"ffmpeg 定位失败: {exc}")
        return False
    _print(CHECK_MARK, f"ffmpeg source={info.source}, path={info.ffmpeg}")
    _print(CHECK_MARK, f"ffmpeg version={info.version}")
    return True


def main() -> int:
    """脚本入口。任一必要检查失败即返回 1。"""
    print("=== LessonCut 环境自检 ===")
    checks = (
        ("Python", check_python),
        ("依赖", check_imports),
        ("WebView2", check_webview2_runtime),
        ("FFmpeg", check_ffmpeg),
    )
    failed: list[str] = []
    for name, fn in checks:
        print(f"\n[{name}]")
        try:
            if not fn():
                failed.append(name)
        except Exception as exc:  # noqa: BLE001
            failed.append(name)
            _print(FAIL_MARK, f"{name} 检测抛异常: {exc}")
    print("\n=== 结果 ===")
    if failed:
        _print(FAIL_MARK, f"以下检查未通过: {', '.join(failed)}")
        return 1
    _print(CHECK_MARK, "全部检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
