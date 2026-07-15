@echo off
REM 开发期运行 pytest。
setlocal
cd /d "%~dp0\.."
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pytest app\tests -v
) else (
    python -m pytest app\tests -v
)
