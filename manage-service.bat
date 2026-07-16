@echo off
chcp 65001 >nul
title Mini-Agent Robot 服务管理

:menu
cls
echo ========================================
echo    Mini-Agent Robot 服务管理面板
echo ========================================
echo.
sc query MiniAgentRobot >nul 2>&1
if %errorlevel% equ 0 (
    for /f "tokens=2 delims=: " %%a in ('sc query MiniAgentRobot ^| find "STATE"') do (
        if "%%a"=="RUNNING" (
            echo  服务状态: [正在运行]
        ) else (
            echo  服务状态: [已停止]
        )
    )
) else (
    echo  服务状态: [未安装]
)
echo.
echo  1. 启动服务
echo  2. 停止服务
echo  3. 重启服务
echo  4. 安装/重新配置服务
echo  5. 删除服务
echo  6. 打开服务管理面板 (services.msc)
echo  7. 查看服务日志
echo  8. 打开浏览器访问 Robot
echo  0. 退出
echo.
set /p choice="请选择操作 (0-8): "

if "%choice%"=="1" goto start
if "%choice%"=="2" goto stop
if "%choice%"=="3" goto restart
if "%choice%"=="4" goto install
if "%choice%"=="5" goto delete
if "%choice%"=="6" goto services
if "%choice%"=="7" goto logs
if "%choice%"=="8" goto browser
if "%choice%"=="0" exit /b
goto menu

:start
echo.
echo [INFO] 正在启动服务...
sc start MiniAgentRobot >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] 服务启动成功！
    timeout /t 3 >nul
    start http://localhost:5002
) else (
    echo [ERROR] 启动失败，请检查服务是否已安装
)
pause
goto menu

:stop
echo.
echo [INFO] 正在停止服务...
sc stop MiniAgentRobot >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] 服务已停止
) else (
    echo [ERROR] 停止失败
)
pause
goto menu

:restart
echo.
echo [INFO] 正在重启服务...
sc stop MiniAgentRobot >nul 2>&1
timeout /t 3 >nul
sc start MiniAgentRobot >nul 2>&1
if %errorlevel% equ 0 (
    echo [OK] 服务重启成功！
    timeout /t 2 >nul
    start http://localhost:5002
) else (
    echo [ERROR] 重启失败
)
pause
goto menu

:install
echo.
echo [INFO] 正在以管理员身份打开 NSSM 配置窗口...
C:\nssm\nssm.exe install MiniAgentRobot
pause
goto menu

:delete
echo.
echo [WARN] 确定要删除服务吗？
set /p confirm="确认删除？(Y/N): "
if /i "%confirm%"=="Y" (
    sc stop MiniAgentRobot >nul 2>&1
    timeout /t 2 >nul
    sc delete MiniAgentRobot >nul 2>&1
    echo [OK] 服务已删除
) else (
    echo [INFO] 已取消
)
pause
goto menu

:services
start services.msc
goto menu

:logs
cls
echo ========================================
echo    服务日志查看
echo ========================================
echo.
echo  NSSM 日志位于：
echo  C:\ProgramData\NSSM\MiniAgentRobot
echo.
echo  1. 查看 stdout 日志
echo  2. 查看 stderr 日志
echo  3. 清空日志目录
echo  4. 返回
echo.
set /p logchoice="请选择: "

if "%logchoice%"=="1" (
    if exist "C:\ProgramData\NSSM\MiniAgentRobot\stdout.txt" (
        notepad "C:\ProgramData\NSSM\MiniAgentRobot\stdout.txt"
    ) else (
        echo [INFO] 暂无日志
        pause
    )
    goto logs
)
if "%logchoice%"=="2" (
    if exist "C:\ProgramData\NSSM\MiniAgentRobot\stderr.txt" (
        notepad "C:\ProgramData\NSSM\MiniAgentRobot\stderr.txt"
    ) else (
        echo [INFO] 暂无日志
        pause
    )
    goto logs
)
if "%logchoice%"=="3" (
    del /Q "C:\ProgramData\NSSM\MiniAgentRobot\*.txt" 2>nul
    echo [OK] 日志已清空
    pause
    goto logs
)
goto menu

:browser
start http://localhost:5002
goto menu
