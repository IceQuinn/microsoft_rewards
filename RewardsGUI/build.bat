@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================================
echo   Microsoft Rewards 搜索助手 - 打包脚本
echo ============================================================
echo.

echo [1/5] 清理旧的 build / dist ...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist RewardsSearchHelperV5.spec del /q RewardsSearchHelperV5.spec
if exist launcher.spec del /q launcher.spec

echo [2/5] 打包 GUI（无控制台窗口）...
pyinstaller --noconfirm --clean ^
    --onedir --windowed --name RewardsSearchHelperV5 ^
    rewards_gui.py
if errorlevel 1 goto :fail

echo [3/5] 打包命令行启动器（有控制台窗口，Edge 靠它才能弹窗）...
pyinstaller --noconfirm --clean ^
    --onedir --console --name launcher ^
    launcher.py
if errorlevel 1 goto :fail

echo [4/5] 组装交付文件夹 ...
set "OUT=RewardsSearchHelper_文件夹版_v5"
if exist "%OUT%" rmdir /s /q "%OUT%"
mkdir "%OUT%"

xcopy /e /i /q "dist\RewardsSearchHelperV5\*" "%OUT%\" >nul
mkdir "%OUT%\launcher"
xcopy /e /i /q "dist\launcher\*" "%OUT%\launcher\" >nul

copy /y rewards_gui.py "%OUT%\" >nul
copy /y rewards_cli.py "%OUT%\" >nul
copy /y launcher.py "%OUT%\" >nul
if exist config.json copy /y config.json "%OUT%\" >nul
if exist 使用说明.txt copy /y 使用说明.txt "%OUT%\" >nul
if exist 启动程序.bat copy /y 启动程序.bat "%OUT%\" >nul
if exist 诊断Edge.bat copy /y 诊断Edge.bat "%OUT%\" >nul

echo [5/5] 清理中间产物 ...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist RewardsSearchHelperV5.spec del /q RewardsSearchHelperV5.spec
if exist launcher.spec del /q launcher.spec

echo.
echo 打包完成：%CD%\%OUT%\RewardsSearchHelperV5.exe
echo.
echo 重要：打包前请确认所在磁盘目录没有被标记 Low 完整性
echo       可以用 icacls 本目录 检查，若出现 Mandatory Label\Low 需要重建目录
goto :eof

:fail
echo.
echo 打包失败，请查看上面的错误信息。
exit /b 1
