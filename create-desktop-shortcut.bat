@echo off
chcp 65001 >nul
title 创建桌面快捷方式

:: ============================================
::  在桌面创建 Mini-Agent Robot 快捷方式
:: ============================================

setlocal enabledelayedexpansion

:: ─── 获取路径 ───
set "BASE_DIR=%~dp0"
set "BASE_DIR=%BASE_DIR:~0,-1%"

:: ─── 创建快捷方式的 VBS 脚本 ───
set "VBS_TEMP=%TEMP%\create_shortcut.vbs"

:: ─── 选择启动模式 ───
cls
echo.
echo   ╔══════════════════════════════════════════╗
echo   ║       创建桌面快捷方式                    ║
echo   ╚══════════════════════════════════════════╝
echo.
echo   请选择启动模式：
echo.
echo   [1] 标准模式 - 启动后手动打开浏览器
echo   [2] 增强模式 - 启动后自动打开浏览器（推荐）
echo.
set /p choice="请输入 1 或 2（默认 2）: "
if "%choice%"=="" set choice=2
if "%choice%"=="1" set "TARGET=%BASE_DIR%\start-robot.bat"
if "%choice%"=="2" set "TARGET=%BASE_DIR%\start-robot-plus.bat"

:: ─── 设置快捷方式名称和图标 ───
set "SHORTCUT_NAME=Mini-Agent Robot 界面"
set "ICON_PATH=%BASE_DIR%\.venv\Scripts\python.exe"

:: ─── 检查目标文件是否存在 ───
if not exist "%TARGET%" (
    echo.
    echo   ❌ 未找到启动文件！
    echo      %TARGET%
    echo.
    pause
    exit /b 1
)

:: ─── 生成 VBS 脚本创建快捷方式 ───
(
echo Set WshShell = WScript.CreateObject("WScript.Shell"^)
echo Set Shortcut = WshShell.CreateShortcut(WshShell.SpecialFolders("Desktop"^) ^& "\%SHORTCUT_NAME%.lnk"^)
echo Shortcut.TargetPath = "%TARGET%"
echo Shortcut.WorkingDirectory = "%BASE_DIR%"
echo Shortcut.Description = "Mini-Agent Robot 界面 - 实时流式 AI 对话"
echo Shortcut.WindowStyle = 1
echo Shortcut.IconLocation = "%ICON_PATH%, 0"
echo Shortcut.Save
echo WScript.Echo "OK"
) > "%VBS_TEMP%"

:: ─── 执行 VBS 脚本 ───
echo.
echo   正在创建快捷方式...
cscript //nologo "%VBS_TEMP%" >nul 2>&1

if %errorlevel% equ 0 (
    echo.
    echo   ✅ 快捷方式已创建到桌面！
    echo      " %SHORTCUT_NAME% "
    echo.
    echo   双击即可启动 Robot 界面
    echo.
    echo   ─────────────────────────────────
    echo   提示：可以右键快捷方式 ^> 属性，
    echo   在"快捷键"中设置热键快速启动。
    echo   ─────────────────────────────────
) else (
    echo.
    echo   ❌ 创建快捷方式失败
)

:: ─── 清理临时 VBS ───
del /f /q "%VBS_TEMP%" >nul 2>&1

echo.
pause
