@echo off
chcp 65001 >nul
title Mini-Agent Robot 界面

:: ============================================
::  Mini-Agent Robot 界面启动器
::  一键启动 Web Dashboard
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
            echo   [ERROR] 找不到 Python 环境！
            echo.
            echo   请确保已安装 Python 3.10+
            echo.
            pause
            exit /b 1
        )
    )
)

:: ─── 检查依赖 ───
echo.
echo   正在检查依赖...

"%PYTHON%" -c "import fastapi" >nul 2>&1
if %errorlevel% neq 0 (
    echo   [INFO] 安装依赖中...
    if exist "%VENV_ACTIVATE%" (
        call "%VENV_ACTIVATE%" >nul 2>&1
    )
    pip install -q fastapi uvicorn 2>nul
    if %errorlevel% neq 0 (
        echo   [ERROR] 依赖安装失败
        pause
        exit /b 1
    )
)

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
echo   ╚══════════════════════════════════════════════════╝
echo.
echo   正在启动服务...
echo.

:: ─── 启动服务器 ───
cd /d "%BASE_DIR%"

if exist "%VENV_ACTIVATE%" (
    call "%VENV_ACTIVATE%" >nul 2>&1
)

echo   服务地址：http://127.0.0.1:5002
echo   按 Ctrl+C 停止服务
echo.

"%PYTHON%" "%BASE_DIR%\dashboard\server.py"

:: ─── 如果服务退出，暂停 ───
echo.
echo   服务已停止。
echo.
pause
