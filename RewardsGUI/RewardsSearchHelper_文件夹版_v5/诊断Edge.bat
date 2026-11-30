@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================================
echo   Edge 启动诊断工具
echo   请把本窗口的全部输出截图发给开发者
echo ================================================================
echo.

set "APP=C:\Program Files (x86)\Microsoft\Edge\Application"
set "UD=%LOCALAPPDATA%\Microsoft\Edge\User Data"

echo [1] Edge 版本目录
dir /b "%APP%" 2>nul
echo.

echo [2] 当前 msedge.exe 进程
tasklist /FI "IMAGENAME eq msedge.exe" 2>nul
echo.

echo [3] Default 配置目录里的锁文件
dir /a "%UD%\Default\LOCK*" 2>nul
dir /a "%UD%\Default\Singleton*" 2>nul
echo.

echo [4] 配置目录是否只读
attrib "%UD%\Default" 2>nul
attrib "%UD%\Default\Preferences" 2>nul
echo.

echo [5] 当前用户 / 权限
whoami
echo.

echo [6] 直接启动 msedge.exe，捕获它自己的报错
echo ---- 开始 ----
"%APP%\msedge.exe" --profile-directory=Default --new-tab "https://www.bing.com/search?q=diag" --enable-logging=stderr --v=1 2>&1
echo ---- 退出码: %ERRORLEVEL% ----
echo.

echo [7] 1 秒后再看 msedge.exe 进程
ping -n 3 127.0.0.1 >nul
tasklist /FI "IMAGENAME eq msedge.exe" 2>nul
echo.

echo [8] 尝试 msedge_proxy.exe
"%APP%\msedge_proxy.exe" --profile-directory=Default --new-tab "https://www.bing.com/search?q=diag2"
echo ---- proxy 退出码: %ERRORLEVEL% ----
ping -n 3 127.0.0.1 >nul
tasklist /FI "IMAGENAME eq msedge.exe" 2>nul
echo.

echo ================================================================
echo   以上全部内容就是诊断信息，请截图发给开发者
echo ================================================================
pause
