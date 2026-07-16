@echo off
chcp 65001 >nul
title Mini-Agent Robot 服务安装向导

echo ========================================
echo    Mini-Agent Robot 服务安装向导
echo ========================================
echo.

:: 检查管理员权限
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [INFO] 需要管理员权限，正在请求提升...
    echo.
    :: 重新以管理员身份运行自己
    mshta "javascript:var shell=new ActiveXObject('Shell.Application');shell.ShellExecute('%~s0','','','runas',1);close();"
    exit /b
)

echo [OK] 已获取管理员权限
echo.

:: 检查 NSSM
if not exist "C:\nssm\nssm.exe" (
    echo [WARN] 未找到 C:\nssm\nssm.exe
    echo.
    set /p download="是否自动下载 NSSM？(Y/n): "
    if /i "!download!" neq "n" (
        echo [INFO] 正在下载 NSSM...
        curl -L -o "%TEMP%\nssm.zip" https://nssm.cc/release/nssm-2.24.zip
        echo [INFO] 正在解压...
        tar -xf "%TEMP%\nssm.zip" -C "%TEMP%"
        if not exist "C:\nssm" mkdir C:\nssm
        copy /Y "%TEMP%\nssm-2.24\win64\nssm.exe" "C:\nssm\nssm.exe"
        echo [OK] NSSM 已安装到 C:\nssm\nssm.exe
    ) else (
        echo [ERROR] 请手动下载 NSSM：https://nssm.cc/download
        pause
        exit /b
    )
)

echo [OK] NSSM 已就绪
echo.
echo ========================================
echo  即将打开 NSSM 服务配置窗口
echo  请按以下参数填写：
echo ========================================
echo.
echo [Application 选项卡]
echo   Path:             %~dp0.venv\Scripts\pythonw.exe
echo   Startup directory: %~dp0
echo   Arguments:        dashboard\server.py
echo.
echo [Details 选项卡]
echo   Display name:     Mini-Agent Robot
echo   Description:      Mini-Agent 智能机器人 Web 服务
echo   Startup type:     Automatic (推荐)
echo.
echo [Environment 选项卡]
echo   添加: PYTHONIOENCODING = utf-8
echo.
echo ========================================
echo.
pause
echo.
echo [INFO] 正在打开 NSSM 配置窗口...
echo [INFO] 请按照上面的参数填写，然后点击 "Install Service"
echo.

C:\nssm\nssm.exe install MiniAgentRobot

echo.
if %errorlevel% equ 0 (
    echo [OK] 服务安装完成！
    echo.
    echo 常用管理命令：
    echo   sc start MiniAgentRobot      启动服务
    echo   sc stop MiniAgentRobot       停止服务
    echo   sc delete MiniAgentRobot     删除服务
    echo   "services.msc"              打开服务管理面板
) else (
    echo [WARN] 服务可能未安装成功，请重试
)

echo.
pause
