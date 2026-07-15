@echo off
REM 开发期启动脚本：在仓库根目录直接双击运行 LessonCut。
REM 需要事先执行: pip install -r requirements.txt
setlocal
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
    echo [run_dev] 未检测到 .venv, 使用系统 Python
    python -m app.main
    goto :eof
)
".venv\Scripts\python.exe" -m app.main
