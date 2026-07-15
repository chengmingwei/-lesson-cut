@echo off
REM ============================================================
REM LessonCut PyInstaller onedir 构建
REM 前置：pip install -r requirements.txt pyinstaller
REM 产物：build\dist\LessonCut\LessonCut.exe
REM ============================================================
setlocal enabledelayedexpansion

pushd "%~dp0.."

echo [build_app] 检查 vendor\ffmpeg\bin\ffmpeg.exe ...
if not exist "vendor\ffmpeg\bin\ffmpeg.exe" (
    echo [build_app] 警告：未找到 vendor\ffmpeg\bin\ffmpeg.exe
    echo             可先运行 scripts\fetch_ffmpeg.ps1，或手动放置 ffmpeg/ffprobe。
    echo             继续构建但产物将缺少内置 FFmpeg 二进制。
)

echo [build_app] 清理旧产物 build\ ...
if exist "build\dist" rmdir /s /q "build\dist"
if exist "build\work" rmdir /s /q "build\work"

echo [build_app] 运行 PyInstaller ...
python -m PyInstaller --clean --noconfirm ^
    --distpath "build\dist" ^
    --workpath "build\work" ^
    LessonCut.spec
if errorlevel 1 (
    echo [build_app] PyInstaller 构建失败
    popd
    exit /b 1
)

echo [build_app] 完成，产物在 build\dist\LessonCut\LessonCut.exe
popd
endlocal
exit /b 0
