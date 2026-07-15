@echo off
REM ============================================================
REM LessonCut Inno Setup 打包
REM 前置：先运行 scripts\build_app.bat；安装 Inno Setup 6+ 到 PATH
REM 产物：build\installer\LessonCut-Setup-x64.exe
REM ============================================================
setlocal enabledelayedexpansion

pushd "%~dp0.."

if not exist "build\dist\LessonCut\LessonCut.exe" (
    echo [build_installer] 缺少 build\dist\LessonCut\LessonCut.exe，请先运行 build_app.bat
    popd
    exit /b 1
)

if not exist "installer\MicrosoftEdgeWebview2Setup.exe" (
    echo [build_installer] 警告：installer\MicrosoftEdgeWebview2Setup.exe 未提供
    echo                       将由 Inno Setup 编译时提示错误。
    echo                       请从 https://go.microsoft.com/fwlink/p/?LinkId=2124703 下载后放入 installer\
)

echo [build_installer] 调用 iscc 编译 ...
where iscc >nul 2>nul
if errorlevel 1 (
    echo [build_installer] 未找到 iscc.exe，请安装 Inno Setup 6 并将 %%ProgramFiles(x86)%%\Inno Setup 6 加入 PATH
    popd
    exit /b 1
)

if not exist "build\installer" mkdir "build\installer"
iscc "installer\LessonCut.iss"
if errorlevel 1 (
    echo [build_installer] Inno Setup 编译失败
    popd
    exit /b 1
)

echo [build_installer] 完成，产物在 build\installer\LessonCut-Setup-x64.exe
popd
endlocal
exit /b 0
