@echo off
chcp 65001 >nul
title Mini-Agent Robot 界面

:: ============================================
::  Mini-Agent Robot 界面启动器（增强版）
::  一键启动 + 自动打开浏览器
:: ============================================

:init
color 0b
cls

:: ─── 获取当前目录 ───
set "BASE_DIR=%~dp0"
set "BASE_DIR=%BASE_DIR:~0,-1%"

:: ─── 检测虚拟环境 ───
set "VENV_DIR=%BASE_DIR%\.venv"
set "VENV_ACTIVATE=%VENV_DIR%\Scripts\activate.bat"
set "PYTHON_EXE=%VENV_DIR%\Scripts\python.exe"

if exist "%PYTHON_EXE%" (
    set "PYTHON=%PYTHON_EXE%"
) else (
    where python3 >nul 2>&1
    if %errorlevel% equ 0 (
        set "PYTHON=python3"
    ) else (
        where python >nul 2>&1
        if %errorlevel% equ 0 (
            set "PYTHON=python"
        ) else (
            echo.
            echo   ╔══════════════════════════════════════════╗
            echo   ║          ❌  Python 环境未找到           ║
            echo   ║   请确保已安装 Python 3.10+ 并加入 PATH  ║
            echo   ╚══════════════════════════════════════════╝
            echo.
            pause
            exit /b 1
        )
    )
)

:: ─── 检查依赖 ───
echo.
echo   ⚡ 正在检查依赖...
"%PYTHON%" -c "import fastapi, uvicorn" >nul 2>&1
if %errorlevel% neq 0 (
    echo   📦 安装依赖中（首次运行需要）...
    if exist "%VENV_ACTIVATE%" (
        call "%VENV_ACTIVATE%" >nul 2>&1
    )
    "%PYTHON%" -m pip install -q fastapi uvicorn 2>nul
    if %errorlevel% neq 0 (
        echo.
        echo   ❌ 依赖安装失败，请手动执行：
        echo      pip install fastapi uvicorn
        echo.
        pause
        exit /b 1
    )
    echo   ✅ 依赖安装完成
)
echo   ✅ 依赖检查通过

:: ─── 清屏 ───
cls

:: ─── 显示启动画面 ───
echo.
echo   ╔══════════════════════════════════════════════════╗
echo   ║                                                  ║
echo   ║       ____  _   _       _    _   _               ║
echo   ║      / ___ \ ^| ^| ^| ^| ^| \  / ^| / \              ║
echo   ║     / ^|   ^| ^| ^|_^| ^| ^|  \/  ^|/ _ \             ║
echo   ║     \ ^|___^| ^|_^|  ^|_^| ^|_^|  /^|_^| ___/             ║
echo   ║      \____\___^|____^|____^|_^| \_^|_/              ║
echo   ║                                                  ║
echo   ║         ☰ Mini-Agent Robot 界面                  ║
echo   ║         ⚡ 实时流式 · 工具调用 · 记忆持久化       ║
echo   ║                                                  ║
echo   ║   📍 http://127.0.0.1:5002                      ║
echo   ║   ⌨️  Ctrl+C 停止服务                            ║
echo   ╚══════════════════════════════════════════════════╝
echo.

:: ─── 切换到项目目录 ───
cd /d "%BASE_DIR%"

:: ─── 激活虚拟环境（如果有）───
if exist "%VENV_ACTIVATE%" (
    call "%VENV_ACTIVATE%" >nul 2>&1
)

:: ─── 延迟3秒后自动打开浏览器 ───
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:5002"

:: ─── 启动服务器 ───
"%PYTHON%" "%BASE_DIR%\dashboard\server.py"

:: ─── 服务退出后 ───
echo.
echo   ╔══════════════════════════════════════════╗
echo   ║       服务已停止                          ║
echo   ╚══════════════════════════════════════════╝
echo.
pause
